"""Build and check the starter list of employer boards that ships in packs/employers/.

    python3 scripts/build_starter.py collect --out found.jsonl      about 90 minutes; needs python-jobspy
    python3 scripts/build_starter.py check --in found.jsonl         reads every board live, writes the lists
    python3 scripts/build_starter.py recheck                        reads every shipped board again, drops dead ones

Where the entries come from: Indeed's public search shows, for many openings, the employer's own apply link.
`collect` asks for 20 kinds of work in 38 cities across four countries and keeps those links. Nothing is
taken from a private list. `check` keeps an employer only when its own public board answers with openings in
that country, and writes down where the openings are and what kind of work they are.

Columns: company, ats, slug, country, regions, towns, fields, kind, openings, source, checked
Limits: one search every 2 to 3 seconds, one board request a second per site. A refusal ends that site's turn.
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import csv
import json
import random
import re
import sys
import time
from collections import Counter
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from callback import where  # noqa: E402
from callback.dedupe import norm_company  # noqa: E402
from callback.http import Http  # noqa: E402
from privacy import refused  # noqa: E402
from callback.sources import ats, detect, fields, grow, universe  # noqa: E402

OUT = ROOT / "packs" / "employers"
COLS = ["company", "ats", "slug", "country", "regions", "towns", "fields", "kind", "openings", "source", "checked"]
CC = {"USA": "US", "Canada": "CA", "UK": "GB", "Australia": "AU"}
CITIES = {
    "USA": ["Denver, CO", "Columbus, OH", "Phoenix, AZ", "Houston, TX", "Atlanta, GA", "Chicago, IL", "Seattle, WA", "Los Angeles, CA",
            "Philadelphia, PA", "Boston, MA", "Charlotte, NC", "Minneapolis, MN", "Tampa, FL", "New York, NY", "Nashville, TN", "Kansas City, MO"],
    "Canada": ["Vancouver, BC", "Hamilton, ON", "Toronto, ON", "Calgary, AB", "Edmonton, AB", "Winnipeg, MB", "Ottawa, ON", "Halifax, NS", "Regina, SK"],
    "UK": ["Manchester", "London", "Birmingham", "Leeds", "Glasgow", "Bristol", "Cardiff", "Belfast"],
    "Australia": ["Brisbane QLD", "Sydney NSW", "Melbourne VIC", "Perth WA", "Adelaide SA"]}
KINDS = ["nurse", "care aide support worker", "laboratory assistant", "warehouse", "forklift driver", "truck driver", "electrician",
         "maintenance technician", "construction labourer", "retail store associate", "cook kitchen", "teacher assistant school", "cleaner custodian",
         "administrative assistant", "accountant", "customer service", "marketing", "software developer", "city council public works", "mechanic"]
STAFFING = re.compile(r"staffing|recruit|personnel|talent|temp\b|labou?r (ready|solutions)|manpower|adecco|randstad|resourc", re.I)
PUBLIC = re.compile(r"\b(city of|county|state of|council|government|school|university|college|district|health authority|public|ministry|nhs)\b", re.I)


def collect(out: Path) -> None:
    from jobspy import scrape_jobs
    fails = 0
    with out.open("a", encoding="utf-8") as f:
        for kind in KINDS:
            for country, cities in CITIES.items():
                for city in cities:
                    try:
                        df = scrape_jobs(site_name=["indeed"], search_term=kind, location=city, results_wanted=60, hours_old=720, country_indeed=country)
                        fails = 0
                    except Exception as e:  # noqa: BLE001
                        fails += 1
                        print("failed", country, city, kind, str(e)[:100])
                        if fails >= 2 or re.search(r"\b(403|429)\b", str(e)):
                            print("Stopped: the site is refusing.")
                            return
                        continue
                    for r in df.to_dict("records"):
                        def g(k):
                            return None if r.get(k) != r.get(k) else r.get(k)
                        f.write(json.dumps({"q": [country, city, kind], "title": g("title"), "company": g("company"), "location": g("location"),
                                            "direct": g("job_url_direct"), "site": g("company_url_direct")}) + "\n")
                    f.flush()
                    time.sleep(2 + random.random())


def candidates(path: Path) -> list[dict]:
    """One line per board seen, with the employer name used most."""
    by: dict[tuple, dict] = {}
    for line in path.open(encoding="utf-8"):
        r = json.loads(line)
        hit = detect.detect_in_text(r.get("direct") or "")
        if not hit or hit[0] not in ats.FAMILIES or not r.get("company") or len(hit[1].split("|")[0]) < 2:
            continue
        b = by.setdefault((CC[r["q"][0]], hit[0], hit[1].lower() if hit[0] in ("jazzhr", "bamboohr") else hit[1]), {"names": Counter(), "n": 0})
        b["names"][r["company"].strip()] += 1
        b["n"] += 1
    out = []
    for (cc, a, slug), b in by.items():
        out.append({"company": b["names"].most_common(1)[0][0], "ats": a, "slug": slug, "country": cc, "n": b["n"]})
    return sorted(out, key=lambda e: (-e["n"], e["company"]))


def search_more(path: Path, http, per_country: int, countries: set[str]) -> list[dict]:
    """Employers whose apply link did not name a job system: look at the link and their careers page, most seen first."""
    known = {(e["country"], norm_company(e["company"])) for e in candidates(path)} | {(e["country"], norm_company(e["company"])) for e in shipped()}
    by: dict[tuple, dict] = {}
    for line in path.open(encoding="utf-8"):
        r = json.loads(line)
        cc, nk = CC[r["q"][0]], norm_company(r.get("company") or "")
        if cc not in countries or not nk or (cc, nk) in known or detect.detect_in_text(r.get("direct") or ""):
            continue
        a = by.setdefault((cc, nk), {"company": r["company"].strip(), "country": cc, "link": "", "domain": "", "n": 0})
        a["n"] += 1
        a["link"] = a["link"] or r.get("direct") or ""
        a["domain"] = a["domain"] or universe.norm_domain(r.get("site") or "")
    todo = []
    for cc in countries:
        todo += sorted((a for a in by.values() if a["country"] == cc and (a["link"] or a["domain"])), key=lambda a: -a["n"])[:per_country]
    with cf.ThreadPoolExecutor(max_workers=12) as ex:
        got = [e for e in ex.map(lambda a: grow.look_up(a, http), todo) if e.get("status") == "live"]
    print(f"{len(got)} boards found for {len(todo)} more employers", flush=True)
    return [{"company": e["company"], "ats": e["ats"], "slug": e["slug"], "country": e["country"], "n": 0, "source": "their careers page"} for e in got]


def look(e: dict, http) -> dict | None:
    """Read one board live and describe it, or None when it has nothing readable in that country."""
    try:
        rows, status, note = universe.pull_one({"company": e["company"], "ats": e["ats"], "slug": e["slug"]}, http)
    except Exception as x:  # noqa: BLE001
        status, note, rows = "error", f"{type(x).__name__} {x}"[:80], []
    if status != "ok" or not rows:
        return {**e, "drop": note or status if status != "ok" else "no openings"}
    cc = e["country"]
    here = [r for r in rows if r.get("country") == cc or (not r.get("country") and where.find(r.get("location") or "", cc))]
    if not here:
        return {**e, "drop": "no openings in that country"}
    regions, towns, kinds = Counter(), Counter(), Counter()
    for r in here:
        loc = str(r.get("location") or "").split(";")[0]
        reg = where.region_of(loc, cc)
        if reg:
            regions[reg] += 1
        town = next((b.strip() for b in re.split(r"[,()]| - ", loc) if where.find(f"{b.strip()}, {reg}" if reg else b.strip(), cc)), None)
        if town and not re.search(r"\d", town):
            towns[f"{town}, {reg}" if reg else town] += 1
        if r.get("remote"):
            towns["remote"] += 1
        f = fields.field_of(r.get("title") or "")
        if f:
            kinds[f] += 1
    if not (regions or towns):
        return {**e, "drop": "no places given"}
    n = len(here)
    keep = [f for f, c in kinds.most_common(8) if c >= max(1, 0.03 * n)]
    kind = "agency" if STAFFING.search(e["company"]) else "public" if PUBLIC.search(e["company"]) else "employer"
    return {"company": e["company"], "ats": e["ats"], "slug": e["slug"], "country": cc, "regions": ";".join(r for r, _ in regions.most_common(60)),
            "towns": ";".join(t for t, _ in towns.most_common(12)), "fields": ";".join(keep), "kind": kind, "openings": len(rows),
            "source": e.get("source") or "Indeed apply link", "checked": date.today().isoformat()}


def check(entries: list[dict], http, minutes: float, keep: list[dict] = (), workers: int = 16) -> tuple[list[dict], list[dict]]:
    good, bad, stop = [], [], time.monotonic() + minutes * 60
    done = [0]

    def note(r):
        done[0] += 1
        if done[0] % 50 == 0:
            print(f"{done[0]}/{len(entries)} read", file=sys.stderr, flush=True)
        return r

    def one(e):
        return look(e, http) if time.monotonic() < stop else {**e, "drop": "not checked, out of time"}
    # Systems that answer from one shared site get one worker each, so they never hold up the rest.
    shared = {"adp", "smartrecruiters", "neogov", "workable", "lever", "ashby", "greenhouse", "jobvite", "paylocity"}
    lanes: dict[str, list[dict]] = {}
    for n, e in enumerate(entries):
        host = e["slug"].split("|")[0] if e["ats"] == "ukg" else e["ats"] if e["ats"] in shared else f"pool{n % workers}"
        lanes.setdefault(host, []).append(e)
    with cf.ThreadPoolExecutor(max_workers=len(lanes) or 1) as ex:
        for f in cf.as_completed([ex.submit(lambda es=es: [note(one(e)) for e in es]) for es in lanes.values()]):
            for r in f.result():
                (bad if r.get("drop") else good).append(r)
            write(good + list(keep))
    return good, bad


def write(rows: list[dict]) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for cc in sorted({r["country"] for r in rows}):
        first: dict[tuple, dict] = {}
        for r in rows:  # earlier rows are the fresher ones
            if r["country"] == cc:
                if not refused(" ".join((r["company"], r["slug"], r["fields"]))):
                    r["towns"] = ";".join(t for t in r["towns"].split(";") if not refused(t))
                    first.setdefault((r["ats"], r["slug"].lower()), r)
        mine = sorted(first.values(), key=lambda r: (norm_company(r["company"]), r["ats"], r["slug"]))
        with (OUT / f"{cc.lower()}.csv").open("w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=COLS, extrasaction="ignore", lineterminator="\n")
            w.writeheader()
            w.writerows(mine)


def shipped() -> list[dict]:
    return [r for f in sorted(OUT.glob("*.csv")) for r in csv.DictReader(f.open(encoding="utf-8", newline=""))]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("action", choices=["collect", "check", "recheck"])
    ap.add_argument("--out", type=Path, default=Path("found.jsonl"))
    ap.add_argument("--in", dest="src", type=Path, default=Path("found.jsonl"))
    ap.add_argument("--minutes", type=float, default=60)
    ap.add_argument("--more", type=int, default=0, help="also look up this many other employers per country")
    ap.add_argument("--countries", default="US,CA,GB,AU")
    ap.add_argument("--only", help="check or recheck only this job system, such as workday")
    ap.add_argument("--cache", type=Path, help="folder for pages already read")
    a = ap.parse_args()
    if a.action == "collect":
        collect(a.out)
        return 0
    http = Http(max_requests=30000, per_host_cap=3000, cache_dir=a.cache, cache_ttl=3 * 86400)
    old = shipped()
    todo = old if a.action == "recheck" else candidates(a.src)
    if a.more:
        todo += search_more(a.src, http, a.more, set(a.countries.split(",")))
    if a.action == "check":
        have = {(r["country"], r["ats"], r["slug"].lower()) for r in old}
        todo = [e for e in todo if (e["country"], e["ats"], e["slug"].lower()) not in have]
    keep = old if a.action == "check" else []
    if a.only:
        keep = keep or [e for e in old if e["ats"] != a.only]
        todo = [e for e in todo if e["ats"] == a.only]
    good, bad = check(todo, http, a.minutes, keep or old)
    if a.action == "recheck":  # drop the ones that failed; one we did not get to, or that refused, stays as it was
        wait = {(b["ats"], b["slug"]) for b in bad if re.search("not checked|block|429|403", str(b["drop"]))}
        write(good + keep + [e for e in old if (e["ats"], e["slug"]) in wait])
    print({cc: n for cc, n in Counter(r["country"] for r in shipped()).items()})
    print(f"{len(good)} of {len(todo)} read and kept. Left out: {dict(Counter(re.sub(r'https?://.*', '', str(b['drop']))[:50] for b in bad).most_common(12))}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
