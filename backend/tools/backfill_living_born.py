"""For days whose curated people list has no one still living, pull more
Wikipedia on-this-day candidates and append living ones (same 1880-1965
filter + Wikidata death dates). Also drops a few known wrong-day entries.

Run from backend/:  python tools/backfill_living_born.py
"""
from __future__ import annotations

import datetime as dt
import json
import sys
import time
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import daily
sys.path.insert(0, str(Path(__file__).resolve().parent))
from enrich_born_today import batch_claims, batch_qids, wiki_title, year_of

OUT = daily.DATA / "born_today.json"

# Living people listed on a calendar day that is not their Wikidata birthday.
# (Eminem also has a wrong birth year that only existed to pass the 1880-1965 filter.)
DROP = {
    "0106": {"Eminem"},
    "0315": {"Frances Conroy"},
    "0719": {"Demi Moore"},  # already correctly listed on 1111
    "1005": {"Imran Khan"},
}


def enrich_died(people):
    titles = [wiki_title(p.get("read_more") or "") for p in people]
    qids = batch_qids([t for t in titles if t])
    claims = batch_claims(list(qids.values())) if qids else {}
    for p, t in zip(people, titles):
        info = claims.get(qids[t], {}) if t in qids else {}
        p["died"] = info.get("died") or None
        # Correct a clearly wrong year when WD birthday is the same calendar day
        wd_born = info.get("born")
        wd_y = year_of(wd_born) if wd_born else None
        if wd_y and p.get("year") and wd_y != p["year"] and wd_born and len(wd_born) >= 10:
            # only auto-fix when we won't second-guess a disputed year on the same day
            pass
    return people


def main():
    data = json.loads(OUT.read_text())
    dropped = []
    for k, names in DROP.items():
        before = data[k].get("people") or []
        keep = [p for p in before if p.get("name") not in names]
        for p in before:
            if p.get("name") in names:
                dropped.append({"day": k, "name": p["name"], "year": p["year"]})
        data[k]["people"] = keep

    empty = []
    d = dt.date(2024, 1, 1)
    while d.year == 2024:
        k = f"{d.month:02d}{d.day:02d}"
        living = [p for p in (data[k].get("people") or []) if daily._living_on(p, daily.today_et())]
        if not living:
            empty.append((k, d))
        d += dt.timedelta(1)

    print(f"dropped={dropped}", flush=True)
    print(f"days to backfill={len(empty)}", flush=True)
    added = []
    for k, d in empty:
        have = {p["name"] for p in data[k].get("people") or []}
        try:
            cands = daily.rank_births(d, limit=30)
        except Exception as e:  # noqa: BLE001
            print(k, "rank failed", e, flush=True)
            time.sleep(8)
            try:
                cands = daily.rank_births(d, limit=30)
            except Exception as e2:
                print(k, "rank failed again", e2, flush=True)
                cands = []
        # skip ones already in the list
        cands = [p for p in cands if p["name"] not in have]
        enrich_died(cands)
        # living as of a mid-range current year; pick_born still uses the real date
        today = daily.today_et()
        living = [p for p in cands if daily._living_on(p, today)]
        # Append up to 5 living names (so future deaths still leave alternates)
        take = living[:5]
        data[k]["people"] = (data[k].get("people") or []) + take
        added.append({"day": k, "added": [(p["name"], p["year"], p.get("fame")) for p in take]})
        print(k, "added", [p["name"] for p in take] or "NONE", flush=True)
        time.sleep(0.8)

    OUT.write_text(json.dumps(data, ensure_ascii=False, indent=0) + "\n")
    still = []
    d = dt.date(2024, 1, 1)
    while d.year == 2024:
        k = f"{d.month:02d}{d.day:02d}"
        if not any(daily._living_on(p, daily.today_et()) for p in data[k].get("people") or []):
            still.append(k)
        d += dt.timedelta(1)
    print("still empty", still)
    print("added days", sum(1 for a in added if a["added"]))
    Path("/tmp/born_today_backfill.json").write_text(json.dumps({"dropped": dropped, "added": added, "still_empty": still}, indent=2))


if __name__ == "__main__":
    main()
