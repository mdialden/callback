"""The employer list that grows by itself.

Every search shows employers. This module works out which of them publish openings on a board of their own,
remembers it in me/employers-found.csv, and reads those boards on later runs. Nobody has to fill in a list.

    run(cfg, http, me, search)    search, learn from what it showed, then read the boards just found
    due(store, ...)               which boards to read today
    found(me)                     the list, for a person or another command

Where employers come from
    starter   packs/employers/<country>.csv, chosen by the person's country, region and field of work
    search    any employer seen on any job board; its apply link often gives the board away with no extra request
    probe     for the rest, at most `probe_cap` employers a run get a look at their careers page

Limits: a set number of boards and a set number of minutes per run. A board with matches is read daily, one
without is read less and less often (3, 7, then 14 days). A board that is gone is retired and looked at again
after 30 days. An employer with no readable board is left alone for 60 days. A refusal is left alone for 7.
"""
from __future__ import annotations

import json
import concurrent.futures as cf
import csv
import re
import time
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import urlparse

from .. import paths, titles, where
from ..dedupe import norm_company
from ..http import Blocked, CapReached
from . import ats as ats_mod
from . import detect, fields, universe

FILE = "employers-found.csv"
COLS = ["company", "ats", "slug", "country", "regions", "towns", "fields", "kind", "status", "source", "careers_url", "domain",
        "first_seen", "checked_at", "next_check", "read_at", "next_read", "openings", "fits", "misses", "note"]
READ_CAP, PROBE_CAP, SEED_CAP, RECHECK_CAP, NEOGOV_CAP = 45, 12, 120, 4, 3
NOT_EMPLOYERS = re.compile(r"(^|\.)(indeed|linkedin|glassdoor|ziprecruiter|himalayas|remotive|remoteok|weworkremotely|jobicy|arbeitnow|builtin|"
                           r"google|bayt|naukri|jobbank|usajobs|findajob|adzuna|jooble|talent|monster|seek|reed|totaljobs|charityvillage|"
                           r"wellfound|facebook|instagram|twitter|bebee|jobleads|lensa)\.", re.I)
ANONYMOUS = re.compile(r"^(confidential|private advertiser|anonymous|hiring|company confidential|undisclosed)\b", re.I)


def _day(n: int = 0) -> str:
    return (date.today() + timedelta(days=n)).isoformat()


def key(e: dict) -> str:
    return f"{e.get('ats')}|{e.get('slug')}".lower() if e.get("slug") else "name:" + norm_company(e.get("company") or "")


def load(me) -> dict[str, dict]:
    p = Path(me) / FILE
    if not p.is_file():
        return {}
    with p.open(encoding="utf-8", newline="") as f:
        rows = [{k: (v or "") for k, v in r.items() if k} for r in csv.DictReader(f)]
    return {key(r): r for r in rows if r.get("company") or r.get("slug")}


def save(store: dict[str, dict], me) -> None:
    p = Path(me) / FILE
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLS, extrasaction="ignore")
        w.writeheader()
        for e in sorted(store.values(), key=lambda e: (e.get("status") != "live", str(e.get("company")).lower())):
            w.writerow({k: e.get(k, "") for k in COLS})
    tmp.replace(p)


def found(me) -> list[dict]:
    return list(load(me).values())


# ---------------------------------------------------------------- the shipped starter list

def starter(cc: str) -> list[dict]:
    p = paths.ROOT / "packs" / "employers" / f"{(cc or '').lower()}.csv"
    if not p.is_file():
        return []
    with p.open(encoding="utf-8", newline="") as f:
        return [r for r in csv.DictReader(f) if r.get("slug")]


def _split(v) -> list[str]:
    return [x for x in str(v or "").split(";") if x]


def pick_starter(cc: str, spots: list[tuple], regions: set[str], wanted_fields: list[str], remote: bool = False,
                 cap: int = SEED_CAP) -> list[dict]:
    """Starter boards for this person: their field, and a place near them (or their region for wide employers).
    Nearest and most local first."""
    out = []
    for e in starter(cc):
        fs = _split(e.get("fields"))
        hit = [f for f in wanted_fields if f in fs]
        if wanted_fields and not hit:
            continue
        near = False
        for t in _split(e.get("towns")):
            at = where.find(t, cc)
            if at and any(where.km(at, s) <= r * 1.2 for s, r in spots):
                near = True
                break
        have = set(_split(e.get("regions")))
        # The UK list has no regions; an employer in a dozen towns there is taken as nationwide.
        in_region = bool(regions & have) or not have and len(_split(e.get("towns"))) >= 10
        if not (near or in_region or remote and "remote" in _split(e.get("towns"))):
            continue
        out.append(((0 if near else 1, wanted_fields.index(hit[0]) if hit else 9, len(_split(e.get("regions")))), e))
    out.sort(key=lambda x: (x[0], x[1]["company"]))
    return [{**e, "source": "starter", "status": "live"} for _, e in out[:cap]]


# ---------------------------------------------------------------- choosing what to read

def due(store: dict[str, dict], cap: int = READ_CAP, today: str | None = None, again: bool = False) -> list[dict]:
    """Live boards to read now: those with matches first, then ones never read, then the longest unread. A few
    retired boards whose recheck day has come go last. `again` also takes boards read earlier today, for a search
    that goes round a second time with wider titles."""
    today = today or _day()

    def num(e, k):
        try:
            return int(e.get(k) or 0)
        except ValueError:
            return 0
    live = [e for e in store.values() if e.get("status") == "live" and e.get("slug") and ((e.get("next_read") or "") <= today or again and e.get("read_at") == today)
            and e.get("ats") in ats_mod.FAMILIES]
    order = {id(e): i for i, e in enumerate(live)}
    live.sort(key=lambda e: (-min(1, num(e, "fits")), 0 if not e.get("read_at") else 1, 0 if e.get("source") != "starter" else 1,
                             e.get("read_at") or "", order[id(e)]))
    out, slow = [], 0
    for e in live:
        if e.get("ats") in ("neogov", "hrsmart"):  # these government hosts get one request every 20 seconds
            slow += 1
            if slow > NEOGOV_CAP:
                continue
        out.append(e)
        if len(out) >= cap:
            break
    again = [e for e in store.values() if e.get("status") in ("stale", "blocked") and e.get("slug") and (e.get("next_check") or "") <= today]
    return out + again[:RECHECK_CAP]


def after_read(e: dict, r: dict, fits: int, today: str | None = None) -> None:
    """Update one board from its report line: when to read it next, or whether to retire it."""
    st, note = str(r.get("status") or ""), str(r.get("note") or "")
    if st == "later":
        return
    if e.get("read_at") == (today or _day()):
        fits = max(fits, int(e.get("fits") or 0))  # a second round today never hides the first one's matches
    e["read_at"] = e["checked_at"] = today or _day()
    e["note"] = ""
    if st == "ok":
        e["status"] = "live"
        if not r.get("filtered"):
            e["openings"] = str(r.get("found") or 0)
        e["fits"] = str(fits)
        misses = 0 if fits else int(e.get("misses") or 0) + 1
        e["misses"] = str(misses)
        e["next_read"] = _day(1 if fits else (3, 7, 14)[min(misses, 3) - 1])
    elif st == "blocked":
        e["status"], e["next_check"], e["note"] = "blocked", _day(7), "refused automated reading"
    elif st == "by hand":
        e["status"], e["next_check"], e["note"] = "none", _day(60), note[:100]
    elif re.search(r"\b(404|410)\b|Not Found", note):
        e["status"], e["next_check"], e["note"] = "stale", _day(30), "the board is gone"
    else:
        misses = int(e.get("misses") or 0) + 1
        e["misses"], e["note"] = str(misses), note[:100]
        if misses >= 4:
            e["status"], e["next_check"] = "stale", _day(30)
        else:
            e["next_read"] = _day(1)


# ---------------------------------------------------------------- learning from what a search showed

def _apply_link(row: dict) -> str:
    for u in (row.get("apply_url"), row.get("url")):
        host = (urlparse(str(u or "")).hostname or "")
        if host and not NOT_EMPLOYERS.search("." + host):
            return str(u)
    return ""


def learn(store: dict[str, dict], seen: list[dict], keep=lambda r: True) -> tuple[list[dict], list[dict]]:
    """(boards found from links alone, employers still to look at). No requests are made here."""
    new, ask, names = [], {}, {norm_company(e.get("company") or ""): e for e in store.values()}
    for r in seen:
        co = str(r.get("company") or "").strip()
        nk = norm_company(co)
        if not co or not nk or ANONYMOUS.search(co) or r.get("own_board") or not keep(r):
            continue
        link = _apply_link(r)
        hit = detect.detect_in_text(link) if link else None
        fld = fields.field_of(r.get("title") or "") or ""
        if hit:
            e = {"company": co, "ats": hit[0], "slug": hit[1], "country": r.get("country") or "", "fields": fld, "source": r.get("source") or "search",
                 "first_seen": _day(), "checked_at": _day(), "careers_url": ""}
            k = key(e)
            if k in store:
                continue
            e["status"] = "live" if hit[0] in ats_mod.FAMILIES else "none"
            if e["status"] == "none":
                e["next_check"], e["note"], e["careers_url"] = _day(60), ats_mod.BY_HAND.get(hit[0], ""), link
            store.pop("name:" + nk, None)
            store[k] = names[nk] = e
            ask.pop(nk, None)
            if e["status"] == "live":
                new.append(e)
            continue
        old = names.get(nk)
        if old and (old.get("slug") or (old.get("next_check") or "") > _day()):
            continue
        a = ask.setdefault(nk, {"company": co, "country": r.get("country") or "", "fields": fld, "link": "", "domain": "", "n": 0,
                                "source": r.get("source") or "search"})
        a["n"] += 3 if r.get("title_match") in ("exact", "close") else 1
        a["link"] = a["link"] or link
        a["domain"] = a["domain"] or universe.norm_domain(str(r.get("company_site") or ""))
    return new, sorted(ask.values(), key=lambda a: (-a["n"], not a["link"], a["company"]))


def look_up(a: dict, http) -> dict:
    """Find one employer's board: the apply link, then its careers page, then two well-known systems by name."""
    e = {"company": a["company"], "country": a.get("country") or "", "fields": a.get("fields") or "", "domain": a.get("domain") or "",
         "source": a.get("source") or "search", "first_seen": _day(), "checked_at": _day(), "status": "none", "next_check": _day(60), "careers_url": ""}
    hit = None
    try:
        if a.get("link"):
            try:
                r = http.get(a["link"], ok404=True)
                hit = detect.detect_in_text(r.url) or detect.detect_in_text(r.text[:400000]) if r.status == 200 else None
            except Blocked:
                e["status"], e["next_check"] = "blocked", _day(7)
            except CapReached:
                raise
            except Exception:  # noqa: BLE001
                pass
        if not hit and a.get("domain") and e["status"] != "blocked":
            d = detect.detect("", http, domain=a["domain"], max_pages=3)
            if d["slug"]:
                hit = (d["ats"], d["slug"])
            elif d["ats"] == "blocked":
                e["status"], e["next_check"] = "blocked", _day(7)
        if not hit and e["status"] != "blocked":
            hit = universe.probe(http, a["company"], a.get("domain") or "", max_slugs=1)
    except CapReached:
        e["next_check"] = _day(1)
        return e
    if hit:
        e["ats"], e["slug"] = hit
        e["status"] = "live" if hit[0] in ats_mod.FAMILIES else "none"
        if e["status"] == "none":
            e["note"], e["careers_url"] = ats_mod.BY_HAND.get(hit[0], ""), a.get("link") or ""
        else:
            e["next_check"] = ""
    return e


def earlier_today(raw_json, cfg: dict) -> list[dict]:
    """Openings read from employer boards earlier today. A board is read once a day, so a second search the same
    day would otherwise lose them. They go through the current titles again, in case those changed."""
    from . import screen
    try:
        rows = json.loads(raw_json.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return screen([r for r in rows if r.get("own_board")], cfg)[0]


# ---------------------------------------------------------------- one search, start to finish

def profile_of(cfg: dict) -> dict:
    """Country, places, regions and fields from a search config, for choosing starter boards."""
    from . import catalog
    spots, regions, ccs = [], set(), []
    for p in cfg.get("places") or []:
        cc = catalog.norm_cc(p.get("country")) if (p or {}).get("country") else ""
        text = str((p or {}).get("center") or (p or {}).get("label") or "")
        at = where.find(text, cc) if cc else None
        if at:
            spots.append((at, where.radius_km(p.get("radius"))))
        reg = where.region_of(text, cc)
        if reg:
            regions.add(reg)
        if cc and cc not in ccs:
            ccs.append(cc)
    tt = [t for f in cfg.get("families") or [] for t in (f or {}).get("titles") or []]
    own = fields.fields_for(tt, cfg.get("pack_ids"))  # their own titles first, then neighbours from their pack
    return {"countries": ccs, "spots": spots, "regions": regions, "fields": own,
            "remote": bool((cfg.get("remote") or {}).get("allowed"))}


def run(cfg: dict, http, me, search, *, read_cap: int = READ_CAP, probe_cap: int = PROBE_CAP, minutes: float = 5.0, progress=None,
        again: bool = False):
    """Search with the person's boards added, learn new employers from it, read the new boards.

    `search(cfg, seen)` runs the sources and returns (rows, report); `seen` collects every row shown.
    Returns (rows, report, summary)."""
    store = load(me)
    who = profile_of(cfg)
    mine = {f"{e.get('ats')}|{e.get('slug')}".lower() for e in universe.load_csv(cfg["employers_csv"])} if cfg.get("employers_csv") else set()
    start = len([e for e in store.values() if e.get("status") == "live"])
    for cc in who["countries"]:
        for e in pick_starter(cc, who["spots"], who["regions"], who["fields"], who["remote"]):
            store.setdefault(key(e), {**{k: e.get(k, "") for k in COLS}, "status": "live", "first_seen": _day(), "checked_at": e.get("checked", "")})
    stop = time.monotonic() + minutes * 60
    seen: list[dict] = []
    boards = [e for e in due(store, read_cap, again=again) if key(e) not in mine]
    rows, report = search({**cfg, "boards": boards, "deadline": stop}, seen)
    _record(boards, rows, report)
    near = cfg.get("near") or (lambda r: True)
    new, ask = learn(store, seen, keep=lambda r: near(r) or bool(r.get("title_match")))
    room = max(0.0, stop - time.monotonic())
    looked = []
    if ask and probe_cap and room > 15:
        with cf.ThreadPoolExecutor(max_workers=6) as ex:
            futs = [ex.submit(look_up, a, http) for a in ask[:probe_cap]]
            for f in futs:
                try:
                    looked.append(f.result())
                except Exception:  # noqa: BLE001  (one odd site never stops a search)
                    continue
        for e in looked:
            k = key(e)
            if k not in store or not store[k].get("slug"):
                store[k] = e
                if e["status"] == "live":
                    new.append(e)
    fresh = [e for e in new if key(e) not in mine][:max(10, read_cap - len(boards) // 2)]
    if fresh and time.monotonic() < stop:
        if progress:
            progress(f"reading {len(fresh)} employer boards found in this search")
        only = {**cfg, "channels": {}, "employers_csv": None, "by_hand": [], "boards": fresh, "deadline": stop}
        more, rep2 = search(only, [])
        _record(fresh, more, rep2)
        rows = rows + more
        for k, v in rep2.items():
            report.setdefault(k, v)
    save(store, me)
    live = len([e for e in store.values() if e.get("status") == "live"])
    read = [r for r in report.values() if r.get("own_board") and r.get("status") != "later"]
    return rows, report, {"known": live, "new": len(new), "before": start, "read": len(read), "with_fits": len([r for r in read if r.get("kept")]),
                          "looked_up": len(looked), "waiting": max(0, len(ask) - len(looked)),
                          "later": len([r for r in report.values() if r.get("status") == "later"])}


def _record(boards: list[dict], rows: list[dict], report: dict) -> None:
    for e in boards:
        r = report.get(board_name(e))
        if r:
            after_read(e, r, int(r.get("kept") or 0))


def board_name(e: dict) -> str:
    return f"{e.get('ats')}:{e.get('company') or e.get('slug')}:{str(e.get('slug'))[-24:]}"


SEARCHABLE = {"workday": 60, "ukg": 100, "icims": 60, "neogov": 40, "jibe": 100, "oracle": 60, "smartrecruiters": 100}


def words_for(e: dict, terms: list[str]) -> list[str]:
    """Search words for one board. Small boards are read whole; big ones are searched with the person's titles."""
    size = SEARCHABLE.get(e.get("ats") or "")
    try:
        n = int(e.get("openings") or 0)
    except ValueError:
        n = 0
    if not size or not terms or 0 < n <= size:
        return [""]
    if e.get("ats") in ("neogov",):
        return terms[:1]
    return ([""] if not n else []) + terms[:3]


def read(e: dict, http, terms: list[str]) -> tuple[list[dict], str, str, bool]:
    """(rows, status, note, filtered) for one board."""
    rows, seen, words = [], set(), words_for(e, terms)
    limit = SEARCHABLE.get(e.get("ats") or "", 0)
    for i, w in enumerate(words):
        got, status, note = universe.pull_one({"company": e.get("company"), "ats": e.get("ats"), "slug": e.get("slug"), "kind": e.get("kind") or "employer"},
                                              http, w)
        if status != "ok":
            return rows, status if not rows else "ok", note, bool(w)
        for r in got:
            if r.get("url") not in seen:
                seen.add(r.get("url"))
                r["own_board"] = True
                rows.append(r)
        if w == "" and len(got) < max(limit, 100):  # that was the whole board
            return rows, "ok", "", False
    return rows, "ok", "", words != [""]


def lines(me) -> str:
    """For `status`: one plain sentence about the employer list."""
    s = found(me)
    if not s:
        return ""
    n = {k: len([e for e in s if e.get("status") == k]) for k in ("live", "stale", "blocked", "none")}
    hits = len([e for e in s if e.get("status") == "live" and str(e.get("fits") or "0") != "0"])
    return (f"Employer list: {n['live']} boards read automatically, {hits} with openings that fit you last time"
            + (f", {n['stale'] + n['blocked']} retired for now" if n["stale"] + n["blocked"] else "") + ".")
