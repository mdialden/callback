#!/usr/bin/env python3
"""Rebuild packs/places/<country>.csv: town names with their position, so the search knows that Aurora is next to
Denver and that Hamilton, Ohio is not Hamilton, Ontario.

    python3 scripts/build_places.py [us ca gb au] [--cache <folder>]

Source: Wikidata (query.wikidata.org), which is public domain (CC0). Columns: name, region, lat, lon, size.
size is the population where Wikidata has one, else a rough rank by kind of place; it only breaks ties
between places with the same name.
"""
from __future__ import annotations

import csv
import json
import re
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

from privacy import refused

ROOT = Path(__file__).resolve().parent.parent
UA = "CallbackPlacesBuilder/1.0 (open-source job search tool)"
FIPS = dict(zip("01 02 04 05 06 08 09 10 11 12 13 15 16 17 18 19 20 21 22 23 24 25 26 27 28 29 30 31 32 33 34 35 36 37 38 39 40 "
                "41 42 44 45 46 47 48 49 50 51 53 54 55 56 72".split(),
                "AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH OK "
                "OR PA RI SC SD TN TX UT VT VA WA WV WI WY PR".split()))
SGC = {"10": "NL", "11": "PE", "12": "NS", "13": "NB", "24": "QC", "35": "ON", "46": "MB", "47": "SK", "48": "AB", "59": "BC",
       "60": "YT", "61": "NT", "62": "NU"}
KIND_SIZE = {"Q1002812": 250000, "Q211690": 250000, "Q1187811": 250000, "Q18511725": 20000, "Q1115575": 1000, "Q1549591": 900000, "Q515": 200000, "Q3957": 30000, "Q188509": 8000}
LABEL = 'rdfs:label ?l. FILTER(LANG(?l)="en")'
QUERIES = {
    "us": [f'SELECT ?l ?c ?code (MAX(?p) AS ?pop) WHERE {{ ?x wdt:P774 ?code; wdt:P625 ?c; wdt:P1082 ?p; {LABEL} FILTER(?p>=2500) }} GROUP BY ?l ?c ?code'],
    "ca": [f'SELECT ?l ?c ?code (MAX(?p) AS ?pop) WHERE {{ ?x wdt:P3012 ?code; wdt:P625 ?c; wdt:P1082 ?p; {LABEL} FILTER(?p>=1000) }} GROUP BY ?l ?c ?code',
           f'SELECT ?l ?c ?r WHERE {{ VALUES ?t {{wd:Q188509 wd:Q123705 wd:Q3957 wd:Q515}} ?x wdt:P31 ?t; wdt:P17 wd:Q16; wdt:P625 ?c; wdt:P131* ?a. ?a wdt:P300 ?r; wdt:P31 wd:Q11828004. ?x {LABEL} }}'],
    "gb": [f'SELECT DISTINCT ?l ?c ?t WHERE {{ VALUES ?t {{wd:Q3957 wd:Q515 wd:Q188509 wd:Q1549591 wd:Q1002812 wd:Q211690 wd:Q1187811 wd:Q1115575 wd:Q18511725}} ?x wdt:P31 ?t; wdt:P17 wd:Q145; wdt:P625 ?c; {LABEL} }}'],
    "au": [f'SELECT DISTINCT ?l ?c ?r ?t WHERE {{ VALUES ?t {{wd:Q188509 wd:Q3957 wd:Q515}} ?x wdt:P31 ?t; wdt:P17 wd:Q408; wdt:P625 ?c; wdt:P131* ?a. ?a wdt:P31 wd:Q5852411; wdt:P300 ?r. ?x {LABEL} }}'],
}


def ask(query: str) -> list[dict]:
    req = urllib.request.Request("https://query.wikidata.org/sparql", headers={"User-Agent": UA, "Accept": "application/sparql-results+json"},
                                 data=urllib.parse.urlencode({"query": query, "format": "json"}).encode())
    with urllib.request.urlopen(req, timeout=100) as r:
        return [{k: v["value"] for k, v in b.items()} for b in json.load(r)["results"]["bindings"]]


def rows(cc: str, found: list[dict]) -> list[tuple]:
    out: dict[tuple, tuple] = {}
    for b in found:
        m = re.match(r"Point\((-?[\d.]+) (-?[\d.]+)\)", b.get("c", ""))
        name = re.sub(r"\s*\(.*?\)|,.*$", "", b.get("l", "")).strip()
        if not m or not name or len(name) > 40 or "|" in name:
            continue
        code = b.get("code", "")
        region = {"us": FIPS.get(code[:2], ""), "ca": SGC.get(code[:2], "")}.get(cc, "") or b.get("r", "")[3:]
        if cc == "us" and (not region or re.search(r"\b(township|county)\b", name, re.I)):
            continue
        size = int(float(b.get("pop") or KIND_SIZE.get(b.get("t", "").rsplit("/", 1)[-1], 3000)))
        lat, lon = round(float(m.group(2)), 2), round(float(m.group(1)), 2)
        key = (name.lower(), region, round(lat, 1), round(lon, 1))
        if key not in out or out[key][4] < size:
            out[key] = (name, region, lat, lon, size)
    if cc == "gb":  # a parish is only useful when no town shares its name
        towns = {k[0] for k, v in out.items() if v[4] > 1000}
        out = {k: v for k, v in out.items() if v[4] > 1000 or k[0] not in towns}
    return sorted(out.values())


def main(argv: list[str]) -> int:
    cache = Path(argv[argv.index("--cache") + 1]) if "--cache" in argv else None
    for cc in [a for a in argv if a in QUERIES] or list(QUERIES):
        found = []
        for n, q in enumerate(QUERIES[cc]):
            f = cache / f"{cc}-{n}.json" if cache else None
            if f and f.is_file():
                found += json.loads(f.read_text())
                continue
            got = ask(q)
            if f:
                f.write_text(json.dumps(got))
            found += got
            time.sleep(5)
        p = ROOT / "packs" / "places" / f"{cc}.csv"
        p.parent.mkdir(parents=True, exist_ok=True)
        data = [r for r in rows(cc, found) if not refused(str(r[0]))]
        with p.open("w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh, lineterminator="\n")
            w.writerow(["name", "region", "lat", "lon", "size"])
            w.writerows(data)
        print(f"{p.relative_to(ROOT)}: {len(data)} places")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
