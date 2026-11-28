"""Civics + Federalist slides (main walls, server-only via the firmware's sports-trivia slot)."""
import datetime as dt
import json
import re
import sys
from collections import Counter
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
import daily  # noqa: E402
import dy_layout as L  # noqa: E402

FACTS = json.loads((ROOT / "daily" / "civics_facts.json").read_text())
QUOTES = json.loads((ROOT / "daily" / "federalist_quotes.json").read_text())
OFFICIAL = re.compile(r"^https://([\w.-]+\.)?(gov|edu)/|^https://(www\.)?(archives\.gov|supremecourt\.gov)/")
FED51 = ("If men were angels, no government would be necessary. If angels were to govern men, "
         "neither external nor internal controls on government would be necessary.")
FW = ROOT.parent / "firmware" / "include" / "DisplayManager.h"


@pytest.fixture(autouse=True)
def _default_cycle(monkeypatch):
    monkeypatch.delenv("TRIVIA_SLOT_CYCLE", raising=False)


# ---- data ------------------------------------------------------------------
def test_fact_count_and_unique():
    assert 25 <= len(FACTS) <= 30
    assert len({f["id"] for f in FACTS}) == len(FACTS)
    assert len({f["text"] for f in FACTS}) == len(FACTS)


def test_every_fact_has_official_source_and_verification_date():
    for f in FACTS:
        assert f["sources"], f["id"]
        for u in f["sources"]:
            assert OFFICIAL.match(u), (f["id"], u)
        assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", f["verified"]), f["id"]


def test_three_branches_covered_evenly():
    c = Counter(f["branch"] for f in FACTS)
    assert set(c) == {"LEGISLATIVE BRANCH", "EXECUTIVE BRANCH", "JUDICIAL BRANCH"}
    assert min(c.values()) >= 8


def test_panel_safe_ascii_and_fit():
    for f in FACTS:
        for k in ("title", "topic", "text"):
            s = f[k]
            assert s == daily.ascii_(s), (f["id"], k)       # survives ascii_() unchanged
            assert "^" not in s
        ok, msg = L.fits(f["title"], f["topic"], f["text"])
        assert ok, (f["id"], msg)
        assert L.pages(f["topic"], f["text"]) <= 2, f["id"]   # <= 24 s at the default 12 s/page
        assert len(L.wrap(f["text"])) != 6, f["id"]           # 6 lines = a lonely 1-line second page


def test_federalist_all_85_papers_verbatim_source_and_fit():
    en = [q for q in QUOTES if q["enabled"]]
    assert sorted(q["number"] for q in en) == list(range(1, 86))         # one quote per paper, Nos. 1-85
    assert len({q["text"] for q in en}) == 85
    jay, madison = {2, 3, 4, 5, 64}, {10, 14, 18, 19, 20, 62, 63} | set(range(37, 59))
    for q in en:
        n = q["number"]
        want = "John Jay" if n in jay else "James Madison" if n in madison else "Alexander Hamilton"
        assert q["author"] == want, n
        assert q["title"] == f"FEDERALIST {n}"
        assert q["source"].startswith("https://guides.loc.gov/federalist-papers/text-")
        assert q["source_alt"] == f"https://avalon.law.yale.edu/18th_century/fed{n:02d}.asp"
        assert q["text"] == daily.ascii_(q["text"]) and "^" not in q["text"]
        ok, msg = L.fits(q["title"], q["author"], f'"{q["text"]}"')   # quote marks included
        assert ok, (n, msg)


def test_federalist_51_exact_and_first_in_rotation():
    assert [q["number"] for q in daily.FEDERALIST][:3] == [51, 52, 53] and daily.FEDERALIST[-1]["number"] == 50
    q = daily.FEDERALIST[0]
    assert q["id"] == "fed51-angels" and q["text"] == FED51 and q["author"] == "James Madison"
    assert sum(1 for q in QUOTES if not q["enabled"]) >= 3   # optional extras ship disabled
    assert all(not q["enabled"] or q["id"] != "fed51-ambition" for q in QUOTES)


def test_federalist_rotation_in_order_one_per_appearance():
    days = [dt.date(2026, 11, 28) + dt.timedelta(i) for i in range(0, 8 * 90, 1)]
    fed = [daily.pick_trivia_slot(d)["number"] for d in days if daily.slot_kind(d)[0] == "federalist"]
    assert fed[0] == 51 and fed[:36] == list(range(51, 86)) + [1]
    assert fed[:85] == list(range(51, 86)) + list(range(1, 51))


# ---- picking ----------------------------------------------------------------
def test_deterministic_by_date():
    d = dt.date(2026, 12, 2)
    assert daily.device_daily(d) == daily.device_daily(d)
    assert daily.pick_trivia_slot(d) == daily.pick_trivia_slot(d)


def test_civics_never_repeats_within_a_full_cycle_and_changes_each_appearance():
    days = [dt.date(2026, 1, 1) + dt.timedelta(i) for i in range(366)]
    civ = [d for d in days if daily.slot_kind(d)[0] == "civics"]
    ids = [daily.pick_civics(d)["id"] for d in civ]
    assert all(a != b for a, b in zip(ids, ids[1:]))
    for i in range(0, len(ids) - len(FACTS) + 1):
        assert len(set(ids[i:i + len(FACTS)])) == len(FACTS)   # any 30 appearances in a row are all different
    assert set(ids) == {f["id"] for f in FACTS}


def test_slot_mix_over_a_year_and_all_sports_still_appear():
    days = [dt.date(2026, 1, 1) + dt.timedelta(i) for i in range(365)]
    kinds = Counter(daily.pick_trivia_slot(d)["kind"] for d in days)
    assert set(kinds) == {"civics", "federalist", "olympics", "nfl", "mlb", "ufc"}
    assert kinds["civics"] >= 130 and 40 <= kinds["federalist"] <= 50
    for k in ("olympics", "nfl", "mlb", "ufc"):
        assert kinds[k] >= 40


def test_year_boundary_is_continuous():
    a = daily.pick_trivia_slot(dt.date(2026, 12, 31))
    b = daily.pick_trivia_slot(dt.date(2027, 1, 1))
    assert (a["kind"], a["text"]) != (b["kind"], b["text"])


def test_device_payload_federalist_day():
    d = next(d for d in (dt.date(2026, 11, 28) + dt.timedelta(i) for i in range(8)) if daily.slot_kind(d)[0] == "federalist")
    p = daily.device_daily(d)
    assert d == dt.date(2026, 11, 28)
    assert p["pt"] == "FEDERALIST 51" and p["ps"] == "James Madison"
    assert p["px"] == f'"{FED51}"'
    assert L.fits(p["pt"], p["ps"], p["px"])[0] and L.pages(p["ps"], p["px"]) == 2


def test_device_payload_civics_day_and_sports_day():
    days = [dt.date(2026, 11, 28) + dt.timedelta(i) for i in range(8)]
    civ = next(d for d in days if daily.slot_kind(d)[0] == "civics")
    p = daily.device_daily(civ)
    assert p["pt"].endswith("BRANCH") and p["ps"] and p["px"]
    sp = next(d for d in days if daily.slot_kind(d)[0] == "sports")
    assert daily.device_daily(sp)["pt"].endswith("TRIVIA")


def test_other_device_fields_unchanged_and_payload_small():
    d = dt.date(2026, 12, 2)
    p = daily.device_daily(d)
    assert set(p) == {"d", "w", "wp", "ws", "wd", "wo", "wx", "bn", "by", "bd", "cf", "ct", "cx", "cy", "ck", "mb", "mt",
                      "gt", "gs", "gx", "pt", "ps", "px", "yt", "ys", "yx", "ht", "hs", "hx", "fm", "ff"}
    x = daily.daily(d)
    assert p["gx"] == daily.ascii_(x["earth"]["text"]) and p["yx"] == daily.ascii_(x["yiddish"]["meaning"])
    worst = max(len(json.dumps(daily.device_daily(dt.date(2026, 1, 1) + dt.timedelta(i)))) for i in range(0, 366, 3))
    assert worst < 3500


def test_api_daily_sports_key_unchanged_and_new_keys_additive():
    d = dt.date(2026, 12, 2)
    x = daily.daily(d)
    assert x["sports"] == daily.pick_sports(d)
    assert x["civics"]["id"] and x["federalist"]["number"] in range(1, 86)
    assert x["trivia_slot"]["kind"] in {"civics", "federalist", "olympics", "nfl", "mlb", "ufc"}


def test_slot_cycle_env_override_and_bad_values(monkeypatch):
    monkeypatch.setenv("TRIVIA_SLOT_CYCLE", "civics")
    assert {daily.pick_trivia_slot(dt.date(2026, 12, 1) + dt.timedelta(i))["kind"] for i in range(10)} == {"civics"}
    monkeypatch.setenv("TRIVIA_SLOT_CYCLE", "sports,bogus")
    assert daily.slot_cycle() == daily.DEFAULT_SLOT_CYCLE


def test_mom_wall_simple_mode_gets_civics_and_federalist_in_the_geography_slot():
    for i in range(16):
        d = dt.date(2026, 12, 1) + dt.timedelta(i)
        kind = daily.slot_kind(d)[0]
        main, mom = daily.device_daily(d), daily.device_daily(d, simple=True)
        assert main["gt"] == daily.ascii_(daily.daily(d)["earth"]["title"])          # main walls keep geography / geology
        assert main["pt"] == mom["pt"] and main["px"] == mom["px"]
        if kind in ("civics", "federalist"):
            assert (mom["gt"], mom["gs"], mom["gx"]) == (main["pt"], main["ps"], main["px"])
            assert L.fits(mom["gt"], mom["gs"], mom["gx"])[0]
        else:
            assert (mom["gt"], mom["gs"], mom["gx"]) == (main["gt"], main["gs"], main["gx"])
        assert mom["yx"] == main["yx"] and mom["hx"] == main["hx"] and mom["w"] == main["w"]   # Yiddish/history/word untouched


def test_firmware_simple_mode_draws_the_earth_slot_with_server_title():
    src = FW.read_text()
    simple = src[src.index("int simpleModules"):src.index("if (g_settings.simpleMode) return simpleModules(out);")]
    assert "smEarth && g_settings.dyEarthText.length()) out[n++] = M_EARTH" in simple
    assert "g_settings.dyEarthT).c_str()" in src          # title comes from the payload (gt)


def test_route_picks_mode_from_user_agent():
    pytest.importorskip("dotenv"); pytest.importorskip("ephem")
    from fastapi.testclient import TestClient
    import server
    c = TestClient(server.app)
    d = "2026-12-02"                                       # a civics day
    mom = c.get(f"/api/device/daily?date={d}", headers={"User-Agent": "InfoWall/1.2.23 (simple; id=399a75)"}).json()
    main = c.get(f"/api/device/daily?date={d}", headers={"User-Agent": "InfoWall/1.3.3 (main; id=9ab813)"}).json()
    anon = c.get(f"/api/device/daily?date={d}").json()
    assert mom["gt"] == "JUDICIAL BRANCH" and main["gt"] in ("GEOGRAPHY", "GEOLOGY") and anon["gt"] == main["gt"]
    assert c.get(f"/api/device/daily?date={d}&mode=simple").json()["gt"] == "JUDICIAL BRANCH"
    assert main["pt"] == mom["pt"] == "JUDICIAL BRANCH"
    full = c.get(f"/api/daily?date={d}").json()
    assert full["earth"]["kind"] in ("geography", "geology") and "civics" in full   # mom app Today page unchanged


def test_federalist_disabled_falls_back_to_civics(monkeypatch):
    monkeypatch.setattr(daily, "FEDERALIST", [])
    for i in range(16):
        assert daily.pick_trivia_slot(dt.date(2026, 12, 1) + dt.timedelta(i))["kind"] != "federalist"


# ---- firmware 1.3.3 assumptions (so no reflash / OTA is needed) --------------
def test_firmware_main_walls_only_slot():
    src = FW.read_text()
    line = "if (g_settings.dySpText.length()) out[n++] = M_SPTRIV;"
    assert src.count("out[n++] = M_SPTRIV;") == 1 and line in src
    i_simple = src.index("if (g_settings.simpleMode) return simpleModules(out);")
    i_tv = src.index("if (g_settings.tvOn) {")
    assert i_simple < i_tv < src.index(line)       # Trivia block only runs in normal (main-wall) mode
    simple = src[src.index("int simpleModules"):i_simple] if "int simpleModules" in src else ""
    assert simple and "M_SPTRIV" not in simple                # Mom Wall (simple mode) never draws it
