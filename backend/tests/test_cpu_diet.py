"""Offline tests for the CPU diet: CDN TTLs, poll hints, planes cache."""
from datetime import datetime, timezone

from fastapi.testclient import TestClient

import polling as P
import server


def _t(y, m, d, h, mi=0):  # UTC epoch
    return datetime(y, m, d, h, mi, tzinfo=timezone.utc).timestamp()


def test_quiet_hours_and_market_sessions():
    assert P.is_quiet(P.et_now(_t(2026, 12, 5, 5)))        # midnight ET
    assert not P.is_quiet(P.et_now(_t(2026, 12, 5, 15)))   # 10 AM ET
    assert P.market_session(P.et_now(_t(2026, 12, 4, 15))) == "open"    # Fri 10 AM
    assert P.market_session(P.et_now(_t(2026, 12, 5, 15))) == "closed"  # Sat
    assert P.market_session(P.et_now(_t(2026, 12, 4, 22))) == "after"   # Fri 5 PM


def test_scores_hint_live_is_60():
    assert P.scores_poll_hint([{"highlight": "live"}, {"highlight": "today", "date": "2099-01-01T00:00:00Z"}]) == 60


def test_scores_hint_idle_is_hourly():
    assert P.scores_poll_hint([{"highlight": "offseason"}, {"highlight": "recent"}, {"highlight": "none"}]) == 3600
    assert P.scores_poll_hint([]) == 3600


def test_scores_hint_wakes_before_start():
    now = _t(2026, 12, 5, 22, 0)
    start = "2026-12-06T00:00:00Z"   # 7 PM ET -> 2 h away -> hourly cap
    assert P.scores_poll_hint([{"highlight": "today", "date": start}], now) == 3600
    now = _t(2026, 12, 5, 23, 30)    # 30 min before start -> wake in 20 min
    assert P.scores_poll_hint([{"highlight": "today", "date": start}], now) == 1200
    now = _t(2026, 12, 5, 23, 55)    # 5 min before start -> floor 60
    assert P.scores_poll_hint([{"highlight": "today", "date": start}], now) == 60
    now = _t(2026, 12, 6, 0, 5)      # started but feed not flipped yet
    assert P.scores_poll_hint([{"highlight": "today", "date": start}], now) == 60
    now = _t(2026, 12, 6, 6, 0)      # 6 h past a "pre" game: postponed, stop hammering
    assert P.scores_poll_hint([{"highlight": "today", "date": start}], now) == 3600


def test_scores_hint_tbd_game_day():
    # 05:00Z = midnight ET placeholder
    assert P.scores_poll_hint([{"highlight": "today", "date": "2026-12-06T05:00:00Z"}], _t(2026, 12, 6, 12)) == 900


def test_scores_edge_ttl():
    assert P.scores_edge_ttl(60)[0] <= 60
    assert P.scores_edge_ttl(3600)[0] == 3600


def test_scoreboard_ttl():
    now = _t(2026, 12, 5, 20)
    assert P.scoreboard_ttl({"A": {"state": "in"}}, now) == 60
    assert P.scoreboard_ttl({"A": {"state": "post"}}, now) == 600
    soon = {"A": {"state": "pre", "date": "2026-12-05T21:00:00Z"}}
    assert P.scoreboard_ttl(soon, now) == 60
    far = {"A": {"state": "pre", "date": "2026-12-06T01:00:00Z"}}
    assert P.scoreboard_ttl(far, now) == 600


def test_static_ttls_stretch_at_night():
    day = P.et_now(_t(2026, 12, 5, 15))
    night = P.et_now(_t(2026, 12, 5, 6))
    assert P.static_ttl("/api/device/sky", day)[0] == 900
    assert P.static_ttl("/api/device/sky", night)[0] == 3600
    assert P.static_ttl("/api/device/flight", night)[0] == 60
    assert P.static_ttl("/api/device/daily", day) is None   # records check-ins: never cached


def test_markets_and_quotes_ttls():
    day = P.et_now(_t(2026, 12, 4, 15))
    assert P.markets_ttl("Open", day)[0] == 120
    assert P.markets_ttl("Closed", day)[0] == 3600
    assert P.quotes_ttl({"AAPL"}, day)[0] == 120
    assert P.quotes_ttl({"AAPL"}, P.et_now(_t(2026, 12, 5, 15)))[0] == 1800
    assert P.quotes_ttl({"BTC-USD"}, P.et_now(_t(2026, 12, 5, 15)))[0] == 600


def test_endpoint_headers(monkeypatch):
    monkeypatch.setattr(server, "_device_markets_build", lambda: {"st": "Closed", "m": []})
    monkeypatch.setattr(server, "_team_status_one",
                        lambda code: {"highlight": "offseason", "label": "", "date": None})
    monkeypatch.setattr(server, "_apply_postseason", lambda code, s: s)
    c = TestClient(server.app)
    r = c.get("/api/device/markets")
    assert r.status_code == 200
    assert "s-maxage=3600" in r.headers["cache-control"]
    r = c.get("/api/device/scores", params={"teams": "NFL:CAR"})
    assert r.status_code == 200
    assert r.json()["np"] == 3600
    assert "s-maxage=3600" in r.headers["cache-control"]


def test_planes_cached_and_routes_not_refetched(monkeypatch):
    calls = {"n": 0, "route": 0}

    def fake_nearby(lat, lon, radius=25):
        calls["n"] += 1
        return {"flights": []}

    monkeypatch.setattr(server, "flights_nearby", fake_nearby)
    server._planes_cache.clear()
    c = TestClient(server.app)
    for _ in range(3):
        r = c.get("/api/device/planes", params={"lat": 35.58, "lon": -80.86, "radius": 25})
        assert r.status_code == 200
        assert "s-maxage" in r.headers["cache-control"]
    assert calls["n"] == 1
