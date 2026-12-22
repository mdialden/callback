"""Run every source the person's search.yaml turns on, isolate failures, and report what happened.

    rows, report = run_all(search_cfg, http)

report[source] = {"found": n, "kept": n, "status": "ok" | "blocked" | "error" | "not installed" | "needs key" |
                  "by hand", "note": str}
"by hand" lines are places worth checking that have no public feed; the note holds the link.

Channel groups read from search.yaml `channels:`
    general_boards                 indeed linkedin glassdoor ziprecruiter google (python-jobspy), adzuna, jooble,
                                   wellfound, builtin, ycjobs, superpath
    government_banks               usajobs jobbank findajob nhsjobs
    remote_boards                  remotive remoteok weworkremotely himalayas jobicy arbeitnow
    community_and_nonprofit_boards charityvillage
    public_sector_portals, employer_sites, chains_and_local_employers, agencies, unions_and_dispatch,
    schools_and_apprenticeship     entries {employer, url, ats, slug} or a careers URL; read through the
                                   employer's ATS when detected, else the page itself (JSON-LD or posting links)
    newcomer_services, events      listed as by-hand links
`employers_csv:` (a path) adds every employer in that universe file.

Nothing here logs in, applies, or gets around a bot check.
"""
from __future__ import annotations

import concurrent.futures as cf
import re
import time
from collections import Counter
from datetime import datetime, timedelta, timezone

from .. import titles, where
from ..http import Blocked, CapReached
from . import ats as ats_mod
from . import boards, catalog, detect, families, grow, jobspy_boards, pages, pasted, universe  # noqa: F401
from .base import make_row, normalize  # noqa: F401  (re-export)

GENERAL = set(jobspy_boards.SITES)
SITE_GROUPS = {"public_sector_portals": "public", "employer_sites": "employer", "chains_and_local_employers": "employer",
               "agencies": "agency", "unions_and_dispatch": "union", "schools_and_apprenticeship": "public"}
BOARD_GROUPS = ("general_boards", "government_banks", "remote_boards", "community_and_nonprofit_boards")
LINK_GROUPS = ("newcomer_services", "events")
DETAIL_FAMILIES = {"workday", "smartrecruiters", "icims", "jobvite", "jazzhr", "site", "adp", "jobbank", "oracle", "paylocity"}


SLOW = {"jobbank", "usajobs", "findajob"}  # one request every 20 seconds, so few full postings are read


def _terms(cfg: dict, cap: int) -> list[str]:
    out: list[str] = []
    for fam in cfg.get("families") or []:
        for t in (fam or {}).get("titles") or []:
            if t and t not in out:
                out.append(t)
    return out[:cap]


def _places(cfg: dict) -> list[dict]:
    return [p for p in (cfg.get("places") or []) if p and (p.get("center") or p.get("label"))]


def title_words(cfg: dict) -> list[str]:
    words = set()
    for fam in cfg.get("families") or []:
        for t in (fam or {}).get("titles") or []:
            words.add(t.lower())
    return sorted(words)


def _check(title: str, cfg: dict, text: str = ""):
    return titles.check(title, cfg.get("families") or [], pack=cfg.get("pack"), level=cfg.get("level"), text=text)


def title_ok(title: str, cfg: dict, text: str = "") -> bool:
    """Whether a title is worth keeping: the person's job, the same job under another name, or a stretch."""
    return _check(title, cfg, text)[0] is not None


def screen(rows: list[dict], cfg: dict) -> tuple[list[dict], list[dict]]:
    """(kept, left out). Kept rows carry `title_match` (exact, close, stretch) and `family`; the rest say why."""
    kept, left = [], []
    window = int(cfg.get("window_days") or 30)
    fams = cfg.get("families") or []
    for r in rows:
        m, why = _check(r.get("title", ""), cfg, f"{r.get('company') or ''} {r.get('description') or ''}")
        if m is None:
            left.append({**r, "left_out": why})
        elif not fresh(r, window):
            left.append({**r, "left_out": f"posted more than {window} days ago"})
        else:
            if fams:
                r["title_match"] = m.tier
                r.setdefault("family", m.family)
            kept.append(r)
    return kept, left


def fresh(row: dict, days: int) -> bool:
    if not row.get("posted_at") or not days:
        return True
    try:
        d = datetime.fromisoformat(row["posted_at"][:10]).replace(tzinfo=timezone.utc)
    except ValueError:
        return True
    return d >= datetime.now(timezone.utc) - timedelta(days=days)


def _key(name) -> str:
    return str(name).lower().replace(" ", "")


def _cc(p: dict) -> str:
    return catalog.norm_cc(p.get("country")) if p.get("country") else ""


def _site_entry(item, kind: str) -> dict | None:
    """A channel entry -> a universe row, or None when it is just a name with no link."""
    if isinstance(item, dict):
        e = {universe._clean_key(k): v for k, v in item.items()}
        e.setdefault("kind", kind)
        return e
    s = str(item or "").strip()
    if re.match(r"^https?://", s) or re.match(r"^[a-z0-9-]+(\.[a-z0-9-]+)+(/.*)?$", s, re.I):
        url = s if s.startswith("http") else "https://" + s
        return {"company": "", "careers_url": url, "kind": kind}
    return None


def plan_tasks(cfg: dict, http, *, max_terms: int = 6, only: list[str] | None = None) -> tuple[list[tuple], dict]:
    """[(report_name, callable -> rows)], plus report lines that need no fetch (by hand, not installed...)."""
    ch = cfg.get("channels") or {}
    deny = {_key(d) for d in cfg.get("deny_sources") or []}
    for d in cfg.get("deny_sources") or []:
        if "." in str(d):
            http.deny_hosts.add(universe.norm_domain(str(d)))
    terms = _terms(cfg, max_terms) or [""]
    places = _places(cfg) or [{}]
    tasks: list[tuple] = []
    fixed: dict[str, dict] = {}

    only_keys = {_key(o) for o in only or []}

    def want(*names: str) -> bool:
        keys = {_key(n) for n in names if n}
        return not (keys & deny) and (not only_keys or bool(keys & only_keys))

    def note(name, status, text):
        fixed[name] = {"found": 0, "kept": 0, "status": status, "note": text[:200]}

    for group in BOARD_GROUPS:
        for name in ch.get(group) or []:
            if isinstance(name, dict):
                e = _site_entry(name, "employer")
                if e and want("site", e.get("company") or e.get("careers_url", "")):
                    tasks.append((f"site:{e.get('company') or e.get('careers_url')}", _site_task(e, http, terms)))
                continue
            key = _key(name)
            if not want(key):
                continue
            if key in GENERAL:
                if not jobspy_boards.available():
                    note(key, "not installed", "the main job scraper is missing; run: callback repair")
                    continue
                extra = [t for w in terms for t in titles.other_names(w) if t.lower() not in {x.lower() for x in terms}]
                extra = list(dict.fromkeys(extra))
                first = max(1, len(terms) // 2)
                tasks.append((key, _jobspy_task(key, terms + extra[:first], places, extra[first:first + 6], cfg, http)))
            elif key in boards.BOARDS:
                tasks.append((key, _board_task(key, http, terms, places)))
            else:
                e = _site_entry(name, "employer")
                if e:
                    tasks.append((f"site:{e['careers_url']}", _site_task(e, http, terms)))
                else:
                    note(str(name), "by hand", "no automatic reader for this one; check it yourself")

    for group, kind in SITE_GROUPS.items():
        for item in ch.get(group) or []:
            e = _site_entry(item, kind)
            if e is None:
                note(str(item), "by hand", "add its web address to read it automatically")
                continue
            label = e.get("company") or e.get("employer") or e.get("name") or e.get("careers_url") or e.get("slug")
            name = f"{e.get('ats') or 'site'}:{label}"
            if not want(e.get("ats") or "site", str(label), name):
                continue
            tasks.append((name, _site_task(e, http, terms)))

    for group in LINK_GROUPS:
        for item in ch.get(group) or []:
            if isinstance(item, dict) and (item.get("url") or item.get("careers_url")):
                note(str(item.get("name") or item.get("employer") or item.get("url")), "by hand",
                     str(item.get("url") or item.get("careers_url")))
            elif item:
                note(str(item), "by hand", "check this one yourself")

    if cfg.get("employers_csv"):
        for e in universe.load_csv(cfg["employers_csv"]):
            if str(e.get("ats", "")).startswith("stale-"):
                continue
            label = e.get("company") or e.get("careers_url")
            if not want(e.get("ats") or "site", str(label), f"{e.get('ats') or 'site'}:{label}"):
                continue
            tasks.append((f"{e.get('ats') or 'site'}:{label}", _site_task(e, http, terms)))

    for e in cfg.get("boards") or []:  # boards the engine found by itself (grow.py)
        if want(e.get("ats") or "", str(e.get("company") or ""), grow.board_name(e)):
            tasks.append((grow.board_name(e), _own_board_task(e, http, terms, cfg.get("deadline"))))

    for item in cfg.get("by_hand") or []:
        if isinstance(item, dict):
            note(str(item.get("name")), "by hand", str(item.get("url") or ""))
    return tasks, fixed


def _jobspy_task(key, terms, places, more=(), cfg=None, http=None):
    """`more` holds other names for the same work, searched only while the market looks thin (under 40 matches).
    A refusal ends this board for the run: the remaining terms are not tried."""
    def run(out: list):
        host = f"{key} (job scraper)"
        if http is not None and host in http.blocked:
            raise Blocked(http.blocked[host])
        failed = ""
        for p in places:
            for n, t in enumerate([*terms, *more]):
                if n >= len(terms) and len({r["url"] for r in out if title_ok(r["title"], cfg)}) >= 40:
                    break
                try:
                    out += jobspy_boards.search(key, t, p.get("center") or "", _cc(p) or None,
                                                radius_km=where.radius_km(p.get("radius")) if p.get("radius") else None)
                except jobspy_boards.Refused as e:
                    out += e.rows
                    if http is not None:
                        http.mark_blocked(host, str(e))
                    raise
                except jobspy_boards.Failed as e:
                    out += e.rows
                    failed = str(e)
        if failed and not out:
            raise _Status("error", failed)
    return run


def _board_task(key, http, terms, places):
    home = boards.BOARD_COUNTRY.get(key)
    remote = key in boards.REMOTE_BOARDS

    def run(out: list):
        board_places = [{}] if remote else places
        done_scopes: set = set()
        for p in board_places:
            if home and _cc(p) and _cc(p) != home:
                continue
            scope = boards.place_scope(key, p.get("center") or "")
            if scope in done_scopes:
                continue  # this board answers the same for every place in that scope: one pass is enough
            done_scopes.add(scope)
            for t in terms:
                out += boards.fetch_board(key, http, t, p.get("center") or "", _cc(p))
    return run


def _site_task(entry, http, terms):
    def run(out: list):
        got, status, note = universe.pull_one(entry, http, "")
        out += got
        if status != "ok":
            raise _Status(status, note)
    return run


def _own_board_task(entry, http, terms, deadline):
    def run(out: list):
        if deadline and time.monotonic() > deadline:
            raise _Status("later", "out of time; it is first in line next run")
        got, status, note, filtered = grow.read(entry, http, terms)
        out += got
        if status != "ok":
            raise _Status(status, note)
        return {"filtered": filtered}
    run.own_board = True
    return run


class _Status(Exception):
    def __init__(self, status: str, note: str):
        super().__init__(note)
        self.status, self.note = status, note


def settle_places(rows: list[dict]) -> None:
    """An employer whose other openings are all in one area: a site name such as "Saint Joseph Hospital" gets that
    area's town in brackets, so distance can be judged. A place that names another state is not at that town
    ("Kauai, HI" from an employer in Phoenix): it stays as the posting wrote it. `place_guess` keeps the posting's words."""
    at = [(r, where.find(r.get("location") or "", r.get("country"))) for r in rows]
    known = [(r, a) for r, a in at if a]
    if len(known) < 3 or len(known) == len(at):
        return
    town, spot = Counter((r["location"], a) for r, a in known).most_common(1)[0][0]
    if sum(where.km(spot, a) <= 40 for _, a in known) >= 0.9 * len(known):
        for r, a in at:
            loc = str(r.get("location") or "")
            cc = r.get("country") or known[0][0].get("country") or ""
            own, theirs = where.region_of(loc, cc), where.region_of(town, cc)
            if own and theirs and own != theirs:
                continue
            if not a and not r.get("remote") and not re.search(r"\d+ locations?", loc, re.I):
                r["place_guess"] = loc or "no town"
                r["location"] = f"{loc} ({town})" if loc else town
                r["country"] = r.get("country") or known[0][0].get("country")


def enrich(rows: list[dict], http, cap: int) -> int:
    """Fill missing descriptions for up to cap rows. Returns how many were filled."""
    n = 0
    for r in rows:
        if n >= cap:
            break
        if r.get("description") or r.get("ats") not in DETAIL_FAMILIES:
            continue
        if r.get("ats") == "site":
            d = pages.detail(r["url"], http)
            if d:
                r["description"] = d.get("description") or ""
                r["posted_at"] = r.get("posted_at") or (d.get("posted_at") or "")[:10] or None
                r["location"] = r.get("location") or d.get("location") or ""
        else:
            r["description"] = ats_mod.details(r, http)
        n += 1 if r.get("description") else 0
    return n


def run_all(cfg: dict, http, *, pasted_dir=None, max_terms: int = 6, only: list[str] | None = None,
            progress=None, workers: int = 4, details_cap: int = 10, seen: list | None = None,
            left: list | None = None) -> tuple[list[dict], dict]:
    """`seen` collects every row any source showed, `left` the ones not kept and why. cfg may carry `near`, a test
    of whether a row is in the person's places: employer boards cover whole countries, so it is applied to them."""
    fams = cfg.get("families") or []
    near = cfg.get("near")
    report: dict[str, dict] = {}
    rows: list[dict] = []

    if pasted_dir is not None:  # pasted postings always count (L0)
        got = pasted.load_dir(pasted_dir)
        report["pasted"] = {"found": len(got), "kept": len(got), "status": "ok", "note": ""}
        rows += got

    tasks, fixed = plan_tasks(cfg, http, max_terms=max_terms, only=only)

    def do(task):
        name, fn = task
        if progress:
            progress(name)
        got: list[dict] = []
        status, note = "ok", ""
        own = getattr(fn, "own_board", False)
        extra = {"own_board": True} if own else {}
        try:
            extra.update(fn(got) or {})
        except _Status as e:
            status, note = e.status, e.note
        except boards.NeedsKey as e:
            status, note = "needs key", str(e)
        except Blocked as e:
            status, note = "blocked", str(e)
        except CapReached as e:
            status, note = "error", str(e)
        except Exception as e:  # noqa: BLE001
            status, note = "error", f"{type(e).__name__}: {e}"
        kept, out = screen(got, cfg)

        if own:
            settle_places(got)

        def close_by():
            nonlocal kept
            if own and near:
                far = [r for r in kept if not near(r)]
                out.extend({**r, "left_out": "outside your places"} for r in far)
                kept = [r for r in kept if near(r)]
        close_by()
        if details_cap and kept:
            try:
                enrich(kept, http, min(details_cap, 4) if name in SLOW else details_cap)
            except Exception:  # noqa: BLE001  (descriptions are a bonus)
                pass
            close_by()  # some boards only name the towns on the posting itself
        if own:
            blank = [r for r in kept if not r.get("location") and not r.get("remote")]
            out.extend({**r, "left_out": "the posting gives no town"} for r in blank)
            kept = [r for r in kept if r not in blank]
        if seen is not None:
            seen.extend(got)
        if left is not None:
            left.extend(out)
        if got and status in ("blocked", "error"):
            note = f"partial: {note}"
        return name, got, kept, status, note, extra

    results = []
    if tasks:
        with cf.ThreadPoolExecutor(max_workers=max(1, workers)) as ex:
            results = list(ex.map(do, tasks))

    for name, got, kept, status, note, extra in results:
        r = report.setdefault(name, {"found": 0, "kept": 0, "status": status, "note": note[:200], **extra})
        r["found"] += len(got)
        r["kept"] += len(kept)
        rows += kept
    report.update({k: v for k, v in fixed.items() if k not in report})
    if fams:
        families.attribute(rows, fams)
    return rows, report
