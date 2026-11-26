"""Look up Wikidata birth/death dates for daily/born_today.json.

Adds a `died` field (ISO date YYYY-MM-DD, or YYYY if only the year is known,
or null if living / no death date). Reports mismatches vs stored birth years.

Run from backend/:  python tools/enrich_born_today.py
"""
from __future__ import annotations

import json
import sys
import time
import urllib.parse
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import daily

UA = daily.UA
OUT = daily.DATA / "born_today.json"
CACHE = daily.DATA / "born_wikidata_cache.json"
REPORT = Path("/tmp/born_today_audit.json")

WIKI = "https://en.wikipedia.org/w/api.php"
WD = "https://www.wikidata.org/w/api.php"


def wiki_title(url: str) -> str:
    path = urllib.parse.unquote((url or "").split("/wiki/")[-1])
    return path.replace(" ", "_")


def parse_wd_time(claims: dict, pid: str) -> str | None:
    """Return ISO date (or year) from the first P569/P570 claim, else None."""
    for c in (claims or {}).get(pid, []):
        snak = c.get("mainsnak") or {}
        if snak.get("snaktype") != "value":
            continue
        v = (snak.get("datavalue") or {}).get("value") or {}
        t = v.get("time") or ""  # e.g. +1939-11-26T00:00:00Z
        prec = v.get("precision") or 0  # 9=year, 10=month, 11=day
        if not t.startswith("+") and not t.startswith("-"):
            continue
        # +YYYY-MM-DD... or -YYYY-MM-DD... (BCE)
        sign = -1 if t.startswith("-") else 1
        body = t[1:]
        try:
            year = int(body[:4]) if body[4] == "-" else int(body.split("-")[0])
        except ValueError:
            continue
        if sign < 0:
            return f"-{year:04d}"
        if prec >= 11 and len(body) >= 10 and "00-00" not in body[:10] and "-00" not in body[4:10]:
            return body[:10]
        if prec >= 10 and len(body) >= 7 and not body[5:7] == "00":
            return body[:7]  # YYYY-MM (rare; treat as year-month, we mainly need day)
        return f"{year:04d}"
    return None


def batch_qids(titles: list[str]) -> dict[str, str]:
    """enwiki title (underscored) -> Qid, following redirects."""
    out = {}
    for i in range(0, len(titles), 50):
        chunk = titles[i:i + 50]
        for attempt in range(4):
            try:
                r = requests.get(WIKI, headers=UA, timeout=20, params={
                    "action": "query", "prop": "pageprops", "ppprop": "wikibase_item",
                    "titles": "|".join(chunk), "redirects": 1, "format": "json",
                })
                r.raise_for_status()
                data = r.json()
                # Map requested title -> normalized/redirected title
                alias = {t: t for t in chunk}
                for n in data.get("query", {}).get("normalized", []):
                    alias[n["from"].replace(" ", "_")] = n["to"].replace(" ", "_")
                    alias[n["from"]] = n["to"].replace(" ", "_")
                for n in data.get("query", {}).get("redirects", []):
                    frm = n["from"].replace(" ", "_")
                    to = n["to"].replace(" ", "_")
                    # point every alias that currently ends at frm to to
                    for k, v in list(alias.items()):
                        if v.replace(" ", "_") == frm or k.replace(" ", "_") == frm:
                            alias[k] = to
                    alias[frm] = to
                pages = data.get("query", {}).get("pages", {})
                title_to_qid = {}
                for p in pages.values():
                    t = (p.get("title") or "").replace(" ", "_")
                    q = (p.get("pageprops") or {}).get("wikibase_item")
                    if t and q:
                        title_to_qid[t] = q
                for orig in chunk:
                    dest = alias.get(orig, orig).replace(" ", "_")
                    # also try space form
                    q = title_to_qid.get(dest) or title_to_qid.get(dest.replace("_", " "))
                    if not q:
                        # loose: match case-insensitively
                        low = dest.lower()
                        for t, qq in title_to_qid.items():
                            if t.lower() == low or t.replace("_", " ").lower() == dest.replace("_", " ").lower():
                                q = qq
                                break
                    if q:
                        out[orig] = q
                break
            except Exception as e:  # noqa: BLE001
                print("wiki retry", e, flush=True)
                time.sleep(8 * (attempt + 1))
        time.sleep(0.4)
    return out


def batch_claims(qids: list[str]) -> dict[str, dict]:
    out = {}
    uniq = list(dict.fromkeys(qids))
    for i in range(0, len(uniq), 50):
        chunk = uniq[i:i + 50]
        for attempt in range(4):
            try:
                r = requests.get(WD, headers=UA, timeout=20, params={
                    "action": "wbgetentities", "ids": "|".join(chunk),
                    "props": "claims", "format": "json",
                })
                r.raise_for_status()
                for q, e in r.json().get("entities", {}).items():
                    claims = e.get("claims") or {}
                    out[q] = {
                        "born": parse_wd_time(claims, "P569"),
                        "died": parse_wd_time(claims, "P570"),
                    }
                break
            except Exception as e:  # noqa: BLE001
                print("wd retry", e, flush=True)
                time.sleep(8 * (attempt + 1))
        time.sleep(0.4)
    return out


def year_of(iso: str | None) -> int | None:
    if not iso:
        return None
    try:
        return int(iso[:4]) if not iso.startswith("-") else -int(iso[1:].split("-")[0])
    except ValueError:
        return None


def main():
    data = json.loads(OUT.read_text())
    cache = json.loads(CACHE.read_text()) if CACHE.exists() else {}

    people = []  # (mmdd, kind, idx, entry, title)
    for k, v in data.items():
        for kind in ("people", "composers"):
            for i, p in enumerate(v.get(kind) or []):
                t = wiki_title(p.get("read_more") or "")
                people.append((k, kind, i, p, t))

    needed = [t for *_, t in people if t and t not in cache]
    needed = list(dict.fromkeys(needed))
    print(f"entries={len(people)} unique_titles={len({t for *_, t in people if t})} to_fetch={len(needed)}", flush=True)

    if needed:
        qids = batch_qids(needed)
        print(f"got qids={len(qids)} missing={len(needed)-len(qids)}", flush=True)
        claims = batch_claims(list(qids.values()))
        for title, q in qids.items():
            c = claims.get(q) or {}
            cache[title] = {"qid": q, "born": c.get("born"), "died": c.get("died")}
        for t in needed:
            if t not in cache:
                cache[t] = {"qid": None, "born": None, "died": None, "missing": True}
        CACHE.write_text(json.dumps(cache, ensure_ascii=False, indent=0))

    # Apply died + audit
    report = {
        "deceased_people": [],
        "deceased_composers": [],
        "birth_year_mismatch": [],
        "birth_day_mismatch": [],
        "unverified": [],
        "living_people": 0,
        "deceased_people_n": 0,
        "living_composers": 0,
        "deceased_composers_n": 0,
        "days_no_living_people": [],
        "first_pick_deceased": [],
    }
    for k, kind, i, p, t in people:
        info = cache.get(t) or {}
        died = info.get("died")
        born = info.get("born")
        # write died (None if living / unknown)
        p["died"] = died if died else None
        if info.get("missing") or not info.get("qid"):
            report["unverified"].append({"day": k, "kind": kind, "name": p.get("name"), "title": t})
        stored_y = p.get("year")
        wd_y = year_of(born)
        if wd_y and stored_y and wd_y != stored_y:
            report["birth_year_mismatch"].append({
                "day": k, "kind": kind, "name": p.get("name"),
                "stored": stored_y, "wikidata": wd_y, "wd_born": born,
            })
        # Birthday calendar day vs Wikidata (only when precision is a full date)
        if born and len(born) >= 10 and born[4] == "-" and not born.startswith("-"):
            mmdd = born[5:7] + born[8:10]
            if mmdd != k:
                report["birth_day_mismatch"].append({
                    "day": k, "kind": kind, "name": p.get("name"),
                    "stored_day": k, "wd_born": born,
                })
        bucket_l = "living_people" if kind == "people" else "living_composers"
        bucket_d = "deceased_people_n" if kind == "people" else "deceased_composers_n"
        list_d = "deceased_people" if kind == "people" else "deceased_composers"
        if died:
            report[bucket_d] += 1
            report[list_d].append({
                "day": k, "name": p.get("name"), "year": stored_y,
                "died": died, "fame": p.get("fame"), "rank": i,
                "description": p.get("description"),
            })
        else:
            report[bucket_l] += 1

    # Per-day first pick / any living
    for k, v in data.items():
        plist = v.get("people") or []
        living = [p for p in plist if not p.get("died")]
        if plist and plist[0].get("died"):
            report["first_pick_deceased"].append({
                "day": k, "name": plist[0]["name"], "year": plist[0]["year"],
                "died": plist[0]["died"], "next_living": (living[0]["name"] if living else None),
            })
        if not living:
            report["days_no_living_people"].append({
                "day": k, "names": [p["name"] for p in plist],
            })

    # Keep JSON compact like the builder (indent=0 still pretty-prints newlines)
    OUT.write_text(json.dumps(data, ensure_ascii=False, indent=0) + "\n")
    REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2))
    print("wrote", OUT, "and", REPORT, flush=True)
    print("people living/dead", report["living_people"], report["deceased_people_n"])
    print("composers living/dead", report["living_composers"], report["deceased_composers_n"])
    print("first_pick_deceased", len(report["first_pick_deceased"]))
    print("days_no_living_people", len(report["days_no_living_people"]))
    print("birth_year_mismatch", len(report["birth_year_mismatch"]))
    print("birth_day_mismatch", len(report["birth_day_mismatch"]))
    print("unverified", len(report["unverified"]))


if __name__ == "__main__":
    main()
