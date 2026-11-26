"""Born Today: skip deceased people; age is date.year - birth year."""
import datetime as dt
import importlib
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import daily  # noqa: E402


def _reload(monkeypatch, **env):
    for k in ("BORN_DECEASED",):
        monkeypatch.delenv(k, raising=False)
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    return importlib.reload(daily)


def test_tina_turner_skipped_today_elizabeth_blackburn():
    d = dt.date(2026, 11, 26)
    b = daily.pick_born(d)
    assert b is not None
    assert b["name"] == "Elizabeth Blackburn"
    assert b["year"] == 1948
    assert b["age"] == 78
    assert not b.get("died")


def test_tina_still_shown_on_last_living_birthday():
    # Died 2023-05-24; last birthday while living was Nov 26, 2022, age 83.
    b = daily.pick_born(dt.date(2022, 11, 26))
    assert b["name"] == "Tina Turner"
    assert b["year"] == 1939
    assert b["age"] == 83
    assert b["died"] == "2023-05-24"


def test_tina_skipped_on_first_birthday_after_death():
    b = daily.pick_born(dt.date(2023, 11, 26))
    assert b["name"] != "Tina Turner"
    assert b["name"] == "Elizabeth Blackburn"
    assert b["age"] == 2023 - 1948


def test_device_payload_omits_deceased_name():
    payload = daily.device_daily(dt.date(2026, 11, 26))
    assert payload["bn"] == "Elizabeth Blackburn"
    assert payload["by"] == 1948
    assert "Tina" not in payload["bn"]


def test_would_mode_still_picks_tina_and_flags(monkeypatch):
    daily_would = _reload(monkeypatch, BORN_DECEASED="would")
    try:
        b = daily_would.pick_born(dt.date(2026, 11, 26))
        assert b["name"] == "Tina Turner"
        assert b["age"] == 87
        assert b.get("would_have_been") is True
    finally:
        _reload(monkeypatch)


def test_living_on_year_only_death():
    p = {"name": "X", "year": 1940, "died": "2020"}
    assert daily._living_on(p, dt.date(2019, 12, 31))
    assert not daily._living_on(p, dt.date(2020, 1, 1))


def test_skip_assassin_description(monkeypatch):
    daily.BORN = {"0319": {"people": [
        {"name": "Sirhan Sirhan", "year": 1944, "description": "Assassin of Robert F. Kennedy", "died": None},
        {"name": "Safe Name", "year": 1950, "description": "American actor", "died": None},
    ]}}
    try:
        b = daily.pick_born(dt.date(2026, 3, 19))
        assert b["name"] == "Safe Name"
        assert b["age"] == 76
    finally:
        importlib.reload(daily)


def test_no_living_returns_none(monkeypatch):
    daily.BORN = {"0101": {"people": [
        {"name": "Dead Person", "year": 1920, "description": "American writer", "died": "1980-01-02"},
    ]}}
    try:
        assert daily.pick_born(dt.date(2026, 1, 1)) is None
        payload = daily.device_daily(dt.date(2026, 1, 1))
        assert payload["bn"] == ""
        assert payload["by"] == 0
    finally:
        importlib.reload(daily)


def test_every_day_has_a_living_pick_in_2026_or_2028():
    """Curated list (plus backfill) should yield a living pick every day."""
    missing = []
    d = dt.date(2026, 1, 1)
    while d.year == 2026:
        if daily.pick_born(d) is None:
            missing.append(d.isoformat())
        d += dt.timedelta(1)
    # leap day only exists in leap years
    assert daily.pick_born(dt.date(2028, 2, 29)) is not None
    assert missing == []
