"""Read any public jobs page that has no known ATS: a local employer's careers page, a staffing agency's
openings page, a union hall's dispatch board, a city or provincial portal.

Order of trust:
1. schema.org JobPosting data in the page (JSON-LD). Many sites publish it for Google; it is exact.
2. A job feed the page links to (RSS or Atom).
3. Links that look like single postings (path has job, career, posting, vacancy, opening, dispatch...).

Rows from 3 carry only a title and link; run_all can fetch details for the ones that match the person's
titles. Nothing here logs in or submits anything.
"""
from __future__ import annotations

import json
import re
from urllib.parse import urljoin, urlparse

from .base import make_row, strip_html

LD_RX = re.compile(r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>', re.S | re.I)
FEED_RX = re.compile(r'<link[^>]+type=["\']application/(?:rss|atom)\+xml["\'][^>]*>', re.I)
A_RX = re.compile(r'<a\b[^>]*href=["\']([^"\'#]+)["\'][^>]*>(.*?)</a>', re.S | re.I)
POSTING_PATH = re.compile(r"/(jobs?|careers?|postings?|vacanc\w*|openings?|positions?|opportunit\w*|dispatch\w*|"
                          r"job-?details?|requisitions?|employment)(/|\?|-|_|=|\.)", re.I)
NAV_WORDS = {"careers", "jobs", "job search", "search jobs", "apply", "apply now", "home", "login", "log in", "sign in",
             "see all", "view all", "all jobs", "current openings", "open positions", "benefits", "our culture",
             "learn more", "read more", "next", "previous", "back", "privacy", "terms", "contact", "about",
             "job alerts", "create account", "register", "faq", "students", "life at", "why work here"}


def _walk_ld(node, out: list):
    if isinstance(node, list):
        for n in node:
            _walk_ld(n, out)
        return
    if not isinstance(node, dict):
        return
    t = node.get("@type")
    types = t if isinstance(t, list) else [t]
    if "JobPosting" in types:
        out.append(node)
    for key in ("@graph", "itemListElement", "item", "mainEntity"):
        if key in node:
            _walk_ld(node[key], out)


def jsonld_postings(html: str) -> list[dict]:
    found: list[dict] = []
    for raw in LD_RX.findall(html or ""):
        raw = raw.strip().replace("\n", " ")
        try:
            data = json.loads(raw)
        except ValueError:
            try:
                data = json.loads(re.sub(r",\s*([}\]])", r"\1", raw))  # trailing commas, common on hand-made pages
            except ValueError:
                continue
        _walk_ld(data, found)
    return found


def _addr(loc) -> tuple[str, str | None]:
    locs = loc if isinstance(loc, list) else [loc]
    names, cc = [], None
    for l in locs:
        if not isinstance(l, dict):
            if isinstance(l, str):
                names.append(l)
            continue
        a = l.get("address") or {}
        if isinstance(a, str):
            names.append(a)
            continue
        country = a.get("addressCountry")
        if isinstance(country, dict):
            country = country.get("name") or country.get("@id")
        names.append(", ".join(str(x) for x in [a.get("addressLocality"), a.get("addressRegion")] if x) or str(country or ""))
        cc = cc or (str(country) if country else None)
    return "; ".join(n for n in names if n), cc


def _pay(sal) -> str | None:
    if not isinstance(sal, dict):
        return None
    v = sal.get("value") or {}
    cur = sal.get("currency") or ""
    if isinstance(v, dict):
        lo, hi, unit = v.get("minValue"), v.get("maxValue"), v.get("unitText") or ""
        if lo and hi:
            return f"{cur} {lo}-{hi} {unit.lower()}".strip()
        if v.get("value"):
            return f"{cur} {v['value']} {unit.lower()}".strip()
    elif v:
        return f"{cur} {v}".strip()
    return None


def row_from_ld(p: dict, page_url: str, company: str, source: str, kind: str, default_country: str | None) -> dict:
    org = p.get("hiringOrganization") or {}
    org_name = org.get("name") if isinstance(org, dict) else str(org)
    loc, cc = _addr(p.get("jobLocation") or [])
    remote = True if str(p.get("jobLocationType") or "").upper() == "TELECOMMUTE" else None
    if remote and not loc:
        req = p.get("applicantLocationRequirements") or []
        req = req if isinstance(req, list) else [req]
        loc = "Remote (" + ", ".join(str((r or {}).get("name") or "") for r in req if isinstance(r, dict)) + ")"
    ident = p.get("identifier")
    rid = ident.get("value") if isinstance(ident, dict) else ident
    et = p.get("employmentType")
    return make_row(source, company=org_name or company, title=strip_html(str(p.get("title") or "")), location=loc,
                    url=urljoin(page_url, p.get("url") or "") if p.get("url") else page_url,
                    posted_at=p.get("datePosted"), description=str(p.get("description") or ""), ats="site",
                    remote=remote, country=cc, req_id=rid, pay=_pay(p.get("baseSalary")), kind=kind,
                    default_country=default_country, closes_at=str(p.get("validThrough") or "")[:10] or None,
                    employment_type=", ".join(et) if isinstance(et, list) else et)


def posting_links(html: str, page_url: str) -> list[tuple[str, str]]:
    host = urlparse(page_url).hostname or ""
    out, seen = [], set()
    for href, inner in A_RX.findall(html or ""):
        text = re.sub(r"\s+", " ", strip_html(inner)).strip()
        if not (3 <= len(text) <= 120) or text.lower() in NAV_WORDS or text.lower().startswith(("apply", "view all", "see all")):
            continue
        full = urljoin(page_url, href.strip())
        if not full.startswith("http") or full.rstrip("/") == page_url.rstrip("/"):
            continue
        p = urlparse(full)
        if not POSTING_PATH.search(p.path + ("?" + p.query if p.query else "") + "/"):
            continue
        if p.hostname != host and not POSTING_PATH.search(p.path):
            continue
        # a link to a list or search page, not one posting
        if re.search(r"/(jobs?|careers?|search|openings?)/?$", p.path, re.I) and not p.query:
            continue
        if full in seen:
            continue
        seen.add(full)
        out.append((text, full))
    return out[:200]


def parse_page(html: str, page_url: str, company: str = "", source: str = "site", kind: str = "job",
               default_country: str | None = None) -> list[dict]:
    """Rows from one page: JSON-LD postings if present, else posting-like links."""
    ld = jsonld_postings(html)
    if ld:
        return [row_from_ld(p, page_url, company, source, kind, default_country) for p in ld]
    return [make_row(source, company=company, title=t, url=u, ats="site", kind=kind, default_country=default_country)
            for t, u in posting_links(html, page_url)]


def feed_url(html: str, page_url: str) -> str | None:
    for tag in FEED_RX.findall(html or ""):
        href = re.search(r'href=["\']([^"\']+)["\']', tag)
        title = re.search(r'title=["\']([^"\']*)["\']', tag)
        blob = (href.group(1) if href else "") + " " + (title.group(1) if title else "")
        if href and re.search(r"job|career|vacanc|posting|opening|dispatch", blob, re.I):
            return urljoin(page_url, href.group(1))
    return None


def read_page(url: str, http, company: str = "", source: str = "site", kind: str = "job",
              default_country: str | None = None) -> list[dict]:
    html = http.get(url).text
    rows = parse_page(html, url, company, source, kind, default_country)
    if rows and rows[0]["ats"] == "site" and jsonld_postings(html):
        return rows
    feed = feed_url(html, url)
    if feed:
        from .boards import parse_rss
        try:
            got = parse_rss(http.get(feed, check_bot=False).text, source)
            for r in got:
                r.update({"company": r["company"] or company, "ats": "site", "kind": kind, "remote": None})
            if got:
                return got
        except Exception:  # noqa: BLE001  (fall back to links)
            pass
    return rows


def detail(url: str, http) -> dict:
    """Description and dates from one posting page's JSON-LD; {} when the page has none."""
    try:
        ld = jsonld_postings(http.get(url).text)
    except Exception:  # noqa: BLE001
        return {}
    if not ld:
        return {}
    p = ld[0]
    return {"description": strip_html(str(p.get("description") or ""))[:6000], "posted_at": p.get("datePosted"),
            "location": _addr(p.get("jobLocation") or [])[0]}
