"""Employer universe: a CSV of employers the person wants watched -> detect each one's ATS -> pull them all.

CSV columns (only `company` is required; extra columns are kept):
    company, domain, careers_url, ats, slug, kind, region, sector, country, detected_from, checked_at, notes
kind is employer (default), agency, union or public. Header aliases: name/employer -> company,
website -> domain, url -> careers_url, ats_slug -> slug.

    rows = load_csv(path)
    rows = build(rows, http, probe=True)      # fills ats/slug; never re-checks rows that already have one
    write_csv(rows, path)
    jobs, report = pull(rows, http)           # one report line per employer

Slug probing asks each public ATS API whether a board exists for the company's name or domain, and keeps
a hit only when the board's own name matches the company (so 'acme' never lands on someone else's board).
"""
from __future__ import annotations

import csv
import re
import time
from pathlib import Path

from ..http import Blocked, CapReached
from . import ats as ats_mod
from . import detect, pages

FIELDS = ["company", "domain", "careers_url", "ats", "slug", "kind", "region", "sector", "country", "detected_from",
          "checked_at", "notes"]
ALIASES = {"name": "company", "employer": "company", "organisation": "company", "organization": "company",
           "website": "domain", "site": "domain", "url": "careers_url", "careers": "careers_url", "ats_slug": "slug",
           "type": "kind"}
KIND_TO_ROW = {"employer": "job", "public": "job", "agency": "agency", "union": "dispatch"}


def _clean_key(k: str) -> str:
    k = (k or "").strip().lower().replace(" ", "_")
    return ALIASES.get(k, k)


def load_csv(path) -> list[dict]:
    p = Path(path)
    if not p.exists():
        return []
    with p.open(newline="", encoding="utf-8-sig") as f:
        rows = []
        for raw in csv.DictReader(f):
            r = {_clean_key(k): (v or "").strip() for k, v in raw.items() if k}
            if r.get("company") or r.get("careers_url") or r.get("domain"):
                rows.append(r)
    return rows


def write_csv(rows: list[dict], path) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    extra = sorted({k for r in rows for k in r} - set(FIELDS))
    with p.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS + extra, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in FIELDS + extra})


def _n(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def name_ok(company: str, board_name: str) -> bool:
    """The same employer: equal names, or one name is the start of the other ("Riverton" / "Riverton Hardware Inc")."""
    a, b = _n(company), _n(board_name)
    if not a or not b:
        return False
    if a == b:
        return True
    ta, tb = ([w for w in re.findall(r"[a-z0-9]+", s.lower()) if w not in ("the", "inc", "ltd", "llc", "corp", "co", "company", "group", "and")]
              for s in (company, board_name))
    short, long = sorted((ta, tb), key=len)
    if short and long[:len(short)] == short and len("".join(short)) >= 4:
        return True
    s, l = sorted((a, b), key=len)
    return len(s) >= 6 and l.startswith(s)


def norm_domain(d: str) -> str:
    d = re.sub(r"^https?://", "", (d or "").strip().lower()).split("/")[0]
    return d[4:] if d.startswith("www.") else d


def slug_candidates(company: str, domain: str = "") -> list[str]:
    out = []
    root = norm_domain(domain).split(".")[0] if domain else ""
    if root and len(root) >= 3:
        out.append(root)
    squash = _n(re.sub(r"\b(inc|ltd|llc|llp|corp|corporation|limited|the|co|company|group|plc|pty)\b\.?", "", (company or "").lower()))
    if squash and len(squash) >= 3 and squash not in out:
        out.append(squash)
    dashed = re.sub(r"[^a-z0-9]+", "-", re.sub(r"\b(inc|ltd|llc|corp|limited|the)\b\.?", "", (company or "").lower())).strip("-")
    if dashed and dashed not in out and "-" in dashed:
        out.append(dashed)
    return out[:3]


PROBES = [
    ("greenhouse", "https://boards-api.greenhouse.io/v1/boards/{s}"),
    ("lever", "https://api.lever.co/v0/postings/{s}?mode=json&limit=1"),
    ("ashby", "https://api.ashbyhq.com/posting-api/job-board/{s}"),
    ("smartrecruiters", "https://api.smartrecruiters.com/v1/companies/{s}/postings?limit=1"),
    ("recruitee", "https://{s}.recruitee.com/api/offers/"),
    ("workable", "https://apply.workable.com/api/v1/widget/accounts/{s}"),
    ("pinpoint", "https://{s}.pinpointhq.com/postings.json"),
    ("breezy", "https://{s}.breezy.hr/json"),
]


def probe_hit(ats: str, data, company: str) -> bool:
    """Whether a probe answer is this company's live board (pure; tested on fixtures)."""
    if ats == "greenhouse":
        return isinstance(data, dict) and name_ok(company, data.get("name", ""))
    if ats == "lever":
        return isinstance(data, list) and bool(data)
    if ats == "ashby":
        return isinstance(data, dict) and bool(data.get("jobs"))
    if ats == "smartrecruiters":
        if not isinstance(data, dict) or not data.get("totalFound"):
            return False
        nm = ((data.get("content") or [{}])[0].get("company") or {}).get("name", "")
        return name_ok(company, nm)
    if ats == "recruitee":
        return isinstance(data, dict) and bool(data.get("offers"))
    if ats == "workable":
        return isinstance(data, dict) and name_ok(company, data.get("name", ""))
    if ats == "pinpoint":
        return isinstance(data, dict) and bool(data.get("data"))
    if ats == "breezy":
        return isinstance(data, list) and bool(data) and name_ok(company, ((data[0].get("company") or {}).get("name", "")))
    return False


def probe(http, company: str, domain: str = "", max_slugs: int = 3) -> tuple[str, str] | None:
    root = norm_domain(domain).split(".")[0] if domain else ""
    for slug in slug_candidates(company, domain)[:max_slugs]:
        for ats, tpl in PROBES:
            if ats in ("lever", "ashby", "recruitee", "pinpoint") and (len(slug) < 6 or slug != root and len(slug) < 8):
                continue  # these do not say whose board it is, so a short common word proves nothing
            try:
                r = http.get(tpl.format(s=slug), ok404=True, check_bot=False, headers={"Accept": "application/json"})
            except CapReached:
                return None
            except Exception:  # noqa: BLE001  (Blocked or network: try the next family)
                continue
            if r.status != 200 or "json" not in r.headers.get("content-type", ""):
                continue
            try:
                data = r.json()
            except ValueError:
                continue
            if probe_hit(ats, data, company):
                return ats, slug
    return None


def build(rows: list[dict], http, *, do_probe: bool = True, redetect: bool = False, progress=None) -> list[dict]:
    for i, r in enumerate(rows):
        if r.get("ats") and r.get("slug") and not redetect:
            continue
        if r.get("ats") in ats_mod.BY_HAND and not redetect:
            continue
        if progress:
            progress(f"detect {i + 1}/{len(rows)}: {r.get('company')}")
        d = detect.detect(r.get("careers_url") or "", http, domain=r.get("domain") or "")
        r["ats"], r["slug"] = d["ats"], d["slug"]
        r["careers_url"] = r.get("careers_url") or d.get("careers_url") or ""
        r["detected_from"] = d.get("from") or ""
        if r["ats"] in ("unknown", "blocked") and do_probe and r.get("company"):
            hit = probe(http, r["company"], r.get("domain") or "")
            if hit:
                r["ats"], r["slug"], r["detected_from"] = hit[0], hit[1], "probe"
        if r["ats"] == "unknown" and r.get("careers_url"):
            r["ats"] = "site"  # read the page itself (JSON-LD or posting links)
        r["checked_at"] = time.strftime("%Y-%m-%d")
    return rows


def pull_one(entry: dict, http, text: str = "") -> tuple[list[dict], str, str]:
    """(rows, status, note) for one employer / agency / union / portal entry."""
    fam = (entry.get("ats") or "").lower()
    slug = entry.get("slug") or ""
    company = entry.get("company") or entry.get("employer") or entry.get("name") or slug
    kind = KIND_TO_ROW.get((entry.get("kind") or "employer").lower(), "job")
    url = entry.get("careers_url") or entry.get("url") or ""
    default_cc = entry.get("country") or None
    if (not fam or not slug) and url and fam != "site":
        d = detect.detect(url, http, domain=entry.get("domain") or "")
        fam, slug = d["ats"], d["slug"]
    fam = ats_mod.ALIASES.get(fam, fam)
    try:
        if fam in ats_mod.FAMILIES and slug:
            rows = ats_mod.board(fam, slug, company, http, text)
        elif fam == "dayforce" and entry.get("_browser") and slug:
            from . import dayforce
            ns, _, board = slug.replace("/", "|").partition("|")
            rows = dayforce.pull(ns, board or "CANDIDATEPORTAL", company, url=url or None)
        elif fam in ats_mod.BY_HAND:
            return [], "by hand", f"{ats_mod.BY_HAND[fam]}" + (" (or: employers pull --browser)" if fam == "dayforce" else "") + f": {url}"
        elif fam == "blocked":
            return [], "blocked", f"the site refused automated reading; check it by hand: {url}"
        elif url:
            rows = pages.read_page(url, http, company=company, source="site", kind=kind, default_country=default_cc)
            if not rows:
                return [], "by hand", f"no postings readable on this page; check it by hand: {url}"
        else:
            return [], "error", "no careers URL and no ATS found; add the careers page URL"
    except Blocked as b:
        return [], "blocked", str(b)
    except ats_mod.ByHand as e:
        return [], "by hand", f"{e}: {url}"
    for r in rows:
        if kind != "job":
            r["kind"] = kind
        if default_cc and not r.get("country"):
            r["country"] = default_cc
        r.setdefault("lane", entry.get("kind") or "employer")
    return rows, "ok", ""


def pull(rows: list[dict], http, text: str = "") -> tuple[list[dict], dict]:
    out: list[dict] = []
    report: dict[str, dict] = {}
    for e in rows:
        name = f"{e.get('ats') or 'site'}:{e.get('company') or e.get('slug')}"
        try:
            got, status, note = pull_one(e, http, text)
        except CapReached as c:
            report[name] = {"found": 0, "kept": 0, "status": "error", "note": str(c)}
            break
        except Exception as ex:  # noqa: BLE001
            got, status, note = [], "error", f"{type(ex).__name__}: {ex}"
        report[name] = {"found": len(got), "kept": len(got), "status": status, "note": note[:200]}
        out += got
    return out, report


def validate(rows: list[dict], http) -> list[dict]:
    """Mark boards whose public feed answers 404 as stale-<ats> (the slug is kept for the record)."""
    urls = {"greenhouse": "https://boards-api.greenhouse.io/v1/boards/{s}",
            "lever": "https://api.lever.co/v0/postings/{s}?mode=json&limit=1",
            "ashby": "https://api.ashbyhq.com/posting-api/job-board/{s}",
            "recruitee": "https://{s}.recruitee.com/api/offers/",
            "pinpoint": "https://{s}.pinpointhq.com/postings.json",
            "teamtailor": "https://{s}.teamtailor.com/jobs.rss",
            "breezy": "https://{s}.breezy.hr/json"}
    for r in rows:
        tpl = urls.get(r.get("ats") or "")
        if not tpl or not r.get("slug"):
            continue
        try:
            resp = http.get(tpl.format(s=r["slug"]), ok404=True, check_bot=False, use_cache=False)
        except Exception:  # noqa: BLE001
            continue
        if resp.status == 404:
            r["ats"] = "stale-" + r["ats"]
    return rows
