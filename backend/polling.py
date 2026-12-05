"""Polling-load controls for the Info Wall API (CPU diet, Dec 2026).

Why this exists: the Hobby plan allows ~4 CPU-hours/month and the walls poll
every 30 s around the clock. Walls already in the field (Mom's, Jess's, ...)
run old firmware that cannot be told to slow down, so the server does the
work for them:

  * every GET device endpoint is served from Vercel's CDN (Cache-Control
    s-maxage + stale-while-revalidate), so repeat polls never start a function;
  * the TTL follows reality: live game -> short, no game soon -> up to an
    hour, markets closed / overnight -> long;
  * scores also carry a poll hint ("np", seconds) that new firmware obeys.

Pure helpers only (no FastAPI, no network) so they are unit-testable.
"""
from __future__ import annotations

import time
from datetime import datetime
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")

QUIET_START_HOUR = 23   # 11 PM ET
QUIET_END_HOUR = 6      # 6 AM ET

SCORES_LIVE_S = 60          # poll while a followed game is in progress
SCORES_MAX_S = 3600         # never wait longer than an hour between checks
SCORES_LEAD_S = 600         # wake this long before a scheduled start
SCORES_TBD_S = 900          # game today but start time unknown


def et_now(now: float | None = None) -> datetime:
    return datetime.fromtimestamp(time.time() if now is None else now, ET)


def is_quiet(et: datetime) -> bool:
    return et.hour >= QUIET_START_HOUR or et.hour < QUIET_END_HOUR


def market_session(et: datetime) -> str:
    """open | pre | after | closed (US equities, Eastern)."""
    if et.weekday() >= 5:
        return "closed"
    m = et.hour * 60 + et.minute
    if 570 <= m < 960:
        return "open"
    if 240 <= m < 570:
        return "pre"
    if 960 <= m < 1200:
        return "after"
    return "closed"


def header(s_maxage: int, swr: int | None = None) -> str:
    s_maxage = max(1, int(s_maxage))
    swr = max(0, int(s_maxage if swr is None else swr))
    return f"public, s-maxage={s_maxage}, stale-while-revalidate={swr}"


def apply_edge(response, s_maxage: int, swr: int | None = None) -> None:
    response.headers["Cache-Control"] = header(s_maxage, swr)


# path -> (s-maxage, stale-while-revalidate) when NOT in quiet hours
STATIC_TTL = {
    "/api/device/folly": (1800, 3600),
    "/api/device/lake": (3600, 7200),
    "/api/device/tv": (3600, 7200),
    "/api/device/sky": (900, 1800),
    "/api/device/flight": (60, 60),
    "/api/weather/current": (900, 1800),
    "/api/tv/episodes": (3600, 7200),
}
QUIET_MIN_S = 3600


def static_ttl(path: str, et: datetime):
    t = STATIC_TTL.get(path)
    if not t:
        return None
    s, swr = t
    if is_quiet(et) and path != "/api/device/flight":
        s = max(s, QUIET_MIN_S)
    return s, swr


def planes_ttl(et: datetime):
    return (900, 900) if is_quiet(et) else (60, 60)


def vip_ttl(et: datetime):
    return (600, 600) if is_quiet(et) else (120, 120)


def quotes_ttl(symbols, et: datetime):
    sess = market_session(et)
    s = {"open": 120, "pre": 300, "after": 300, "closed": 1800}[sess]
    crypto = any(str(x).upper().endswith("-USD") for x in symbols)
    if crypto:
        s = min(s, 600)
    if is_quiet(et) and not crypto:
        s = max(s, 3600)
    return s, s


def markets_ttl(status: str, et: datetime):
    st = (status or "").lower()
    if st == "open":
        return 120, 120
    if st.startswith("pre"):
        return 300, 300
    if st.startswith("after"):
        return 900, 900
    return 3600, 3600


def parse_epoch(iso) -> float | None:
    if not iso:
        return None
    try:
        return datetime.fromisoformat(str(iso).replace("Z", "+00:00")).timestamp()
    except Exception:  # noqa: BLE001
        return None


def _is_tbd(epoch: float) -> bool:
    et = et_now(epoch)
    return et.hour == 0 and et.minute == 0   # ESPN "time TBD" placeholder


def scores_poll_hint(statuses, now: float | None = None) -> int:
    """Seconds until the wall should ask for scores again.

    live game          -> 60
    game today/soon    -> time until (start - 10 min), clamped 60..3600
    start time TBD     -> 900 on game day
    final / offseason  -> 3600
    """
    now = time.time() if now is None else now
    best = SCORES_MAX_S
    for s in statuses or []:
        hl = (s or {}).get("highlight")
        if hl == "live":
            return SCORES_LIVE_S
        if hl in ("today", "soon", "upcoming"):
            start = parse_epoch((s or {}).get("date"))
            if start is None:
                continue
            if hl == "today" and _is_tbd(start):
                best = min(best, SCORES_TBD_S)
                continue
            until = start - now
            if until <= -4 * 3600:
                continue                       # stale "pre" (postponed): ignore
            cand = SCORES_LIVE_S if until <= 0 else until - SCORES_LEAD_S
            best = min(best, max(SCORES_LIVE_S, min(SCORES_MAX_S, int(cand))))
    return int(max(SCORES_LIVE_S, min(SCORES_MAX_S, best)))


def scores_edge_ttl(np_s: int):
    """CDN TTL for a scores response: a hair under the hint while live so one
    poll in the cycle refreshes it; otherwise the full hint."""
    if np_s <= SCORES_LIVE_S:
        return 45, 30
    return np_s, 60


def team_cache_ttl(data: dict, now: float | None = None) -> int:
    """How long a (non-live) per-team ESPN lookup stays fresh in memory."""
    now = time.time() if now is None else now
    hint = scores_poll_hint([data], now)
    return 120 if hint <= SCORES_LIVE_S * 2 else 1800


def scoreboard_ttl(m: dict, now: float | None = None) -> int:
    """Scoreboard cache: 60 s when something is live or about to start, else 10 min."""
    now = time.time() if now is None else now
    for g in (m or {}).values():
        st = g.get("state")
        if st == "in":
            return 60
        if st == "pre":
            start = parse_epoch(g.get("date"))
            if start is not None and -4 * 3600 < start - now <= 5400:
                return 60
    return 600
