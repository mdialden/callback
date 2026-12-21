"""Detect an employer's ATS (and its board slug) from a careers URL, its page, or its domain.

    detect_in_text(text)            -> (ats, slug) | None     pure, no network
    ats_from_url(url)               -> ats name or ""         pure, for tagging any posting URL
    detect(url, http, domain="")    -> {'ats', 'slug', 'careers_url', 'from'}

detect() reads public pages only: the careers URL, then <domain>/careers and the home page, then up to two
careers-looking links one hop away. A 403, 429 or bot check gives ats='blocked'; nothing is retried.
"""
from __future__ import annotations

import re
from urllib.parse import urljoin, urlparse

PATTERNS: list[tuple[str, re.Pattern, object]] = [
    ("workday", re.compile(r"https?://([a-z0-9-]+)\.(wd\d+)\.myworkdayjobs\.com/(?:wday/cxs/[a-z0-9_-]+/)?(?:[a-z]{2}-[A-Z]{2}/)?([A-Za-z0-9_.-]+)", re.I),
     lambda m: f"{m.group(1).lower()}|{m.group(2).lower()}|{m.group(3)}"),
    ("workday", re.compile(r"https?://(wd\d+)\.myworkdaysite\.com/(?:[a-z]{2}-[A-Z]{2}/)?recruiting/([a-z0-9_-]+)/([A-Za-z0-9_.-]+)", re.I),
     lambda m: f"{m.group(2).lower()}|{m.group(1).lower()}|{m.group(3)}"),
    ("greenhouse", re.compile(r"(?:boards|job-boards)(?:\.eu)?\.greenhouse\.io/(?:embed/job_board(?:/js)?\?for=)?([A-Za-z0-9_-]+)", re.I),
     lambda m: m.group(1).lower()),
    ("greenhouse", re.compile(r"boards-api\.greenhouse\.io/v1/boards/([A-Za-z0-9_-]+)", re.I), lambda m: m.group(1).lower()),
    ("lever", re.compile(r"jobs\.(?:eu\.)?lever\.co/([A-Za-z0-9_.-]+)", re.I), lambda m: m.group(1).lower()),
    ("lever", re.compile(r"api\.lever\.co/v0/postings/([A-Za-z0-9_.-]+)", re.I), lambda m: m.group(1).lower()),
    ("ashby", re.compile(r"jobs\.ashbyhq\.com/([A-Za-z0-9_.%-]+)", re.I), lambda m: m.group(1)),
    ("ashby", re.compile(r"api\.ashbyhq\.com/posting-api/job-board/([A-Za-z0-9_.%-]+)", re.I), lambda m: m.group(1)),
    ("smartrecruiters", re.compile(r"(?:careers|jobs)\.smartrecruiters\.com/([A-Za-z0-9_-]+)", re.I), lambda m: m.group(1)),
    ("smartrecruiters", re.compile(r"api\.smartrecruiters\.com/v1/companies/([A-Za-z0-9_-]+)", re.I), lambda m: m.group(1)),
    ("workable", re.compile(r"apply\.workable\.com/(?:api/v\d/(?:widget/)?accounts/)?([A-Za-z0-9_-]+)", re.I), lambda m: m.group(1).lower()),
    ("recruitee", re.compile(r"https?://([a-z0-9-]+)\.recruitee\.com", re.I), lambda m: m.group(1).lower()),
    ("teamtailor", re.compile(r"https?://([a-z0-9-]+)\.teamtailor\.com", re.I), lambda m: m.group(1).lower()),
    ("bamboohr", re.compile(r"https?://([a-z0-9-]+)\.bamboohr\.com", re.I), lambda m: m.group(1).lower()),
    ("pinpoint", re.compile(r"https?://([a-z0-9-]+)\.pinpointhq\.com", re.I), lambda m: m.group(1).lower()),
    ("breezy", re.compile(r"https?://([a-z0-9-]+)\.breezy\.hr", re.I), lambda m: m.group(1).lower()),
    ("personio", re.compile(r"https?://([a-z0-9-]+)\.jobs\.personio\.(?:de|com)", re.I), lambda m: m.group(1).lower()),
    ("jazzhr", re.compile(r"https?://([a-z0-9-]+)\.applytojob\.com", re.I), lambda m: m.group(1).lower()),
    ("jobvite", re.compile(r"jobs\.jobvite\.com/(?:careers/)?([A-Za-z0-9_-]+)", re.I), lambda m: m.group(1).lower()),
    ("icims", re.compile(r"https?://((?:careers-|jobs-|uscareers-|cacareers-)?[a-z0-9-]+)\.icims\.com", re.I), lambda m: m.group(1).lower()),
    ("neogov", re.compile(r"governmentjobs\.com/careers/([A-Za-z0-9_-]+)", re.I), lambda m: m.group(1).lower()),
    ("neogov", re.compile(r"schooljobs\.com/careers/([A-Za-z0-9_-]+)", re.I), lambda m: m.group(1).lower()),
    ("hrsmart", re.compile(r"https?://([a-z0-9-]+)\.hua\.hrsmart\.com", re.I), lambda m: m.group(1).lower()),
    ("ukg", re.compile(r"https?://(recruiting2?\.ultipro\.(?:com|ca))/([A-Z0-9]+)/JobBoard/([0-9a-f-]{36})", re.I),
     lambda m: f"{m.group(1).lower()}|{m.group(2)}|{m.group(3)}"),
    ("adp", re.compile(r"workforcenow\.adp\.com/[^\"' ]*?cid=([0-9a-f-]{36})", re.I), lambda m: m.group(1)),
    ("dayforce", re.compile(r"jobs\.dayforcehcm\.com/(?:[a-z]{2}-[A-Z]{2}/)?([A-Za-z0-9_-]+)/([A-Za-z0-9_-]+)", re.I),
     lambda m: f"{m.group(1).lower()}|{m.group(2)}"),
    ("taleo", re.compile(r"https?://([a-z0-9-]+)\.taleo\.net", re.I), lambda m: m.group(1).lower()),
    ("successfactors", re.compile(r"https?://(career\d*\.successfactors\.(?:com|eu))", re.I), lambda m: m.group(1)),
    ("oracle", re.compile(r"https?://([a-z0-9-]+\.fa\.[a-z0-9.-]+?oraclecloud\.com)/hcmUI/CandidateExperience(?:/[a-zA-Z-]+)?/sites/([A-Za-z0-9_-]+)", re.I),
     lambda m: f"{m.group(1).lower()}|{m.group(2)}"),
    ("paycom", re.compile(r"paycomonline\.net/v4/ats/web\.php/jobs\?clientkey=([A-Za-z0-9]+)", re.I), lambda m: m.group(1)),
    ("paylocity", re.compile(r"recruiting\.paylocity\.com/recruiting/jobs/All/([0-9a-f-]{36})", re.I), lambda m: m.group(1)),
]
BAD_SLUGS = {"embed", "api", "v1", "jobs", "careers", "job_board", "static", "assets", "www", "app", "js", "search", "home"}
CAREER_LINK = re.compile(r"""href=["']([^"'#]+)["'][^>]*>([^<]{0,80})""", re.I)
CAREER_WORD = re.compile(r"career|jobs|join[- ]?(us|our)|work[- ]with[- ]us|opportunit|employment|hiring|vacanc", re.I)


def detect_in_text(text: str) -> tuple[str, str] | None:
    for ats, rx, slug in PATTERNS:
        for m in rx.finditer(text or ""):
            s = slug(m)
            if s and s.split("|")[0].lower() not in BAD_SLUGS:
                return ats, s
    return None


def ats_from_url(url: str) -> str:
    hit = detect_in_text(url or "")
    return hit[0] if hit else ""


def _domain(d: str) -> str:
    d = (d or "").strip().lower()
    d = re.sub(r"^https?://", "", d).split("/")[0]
    return d[4:] if d.startswith("www.") else d


def detect(url: str, http=None, domain: str = "", max_pages: int = 5) -> dict:
    """{'ats', 'slug', 'careers_url', 'from'}; ats is 'unknown' or 'blocked' when it cannot tell."""
    url = url or ""
    hit = detect_in_text(url)
    if hit:
        return {"ats": hit[0], "slug": hit[1], "careers_url": url, "from": "url"}
    if http is None:
        return {"ats": "unknown", "slug": "", "careers_url": url, "from": "url"}
    from ..http import Blocked, CapReached
    dom = _domain(domain or (urlparse(url).hostname or ""))
    cands = [u for u in [url] if u]
    if dom:
        cands += [f"https://www.{dom}/careers", f"https://{dom}/careers", f"https://www.{dom}/"]
    tried: list[str] = []
    status, note = "unknown", ""
    for cand in cands:
        if cand in tried or len(tried) >= max_pages:
            continue
        tried.append(cand)
        try:
            r = http.get(cand, ok404=True)
        except Blocked as b:
            status, note = "blocked", str(b)
            continue
        except CapReached:
            break
        except Exception as e:  # noqa: BLE001
            note = f"error: {type(e).__name__}"
            continue
        if r.status == 404:
            continue
        page = r.text[:400000]
        hit = detect_in_text(r.url) or detect_in_text(page)
        if hit:
            return {"ats": hit[0], "slug": hit[1], "careers_url": cand, "from": "page"}
        if "jibecdn.com" in page:
            return {"ats": "jibe", "slug": urlparse(r.url).hostname, "careers_url": cand, "from": "page"}
        links = []
        for href, label in CAREER_LINK.findall(page):
            if CAREER_WORD.search(href) or CAREER_WORD.search(label):
                full = urljoin(r.url, href.strip())
                if full.startswith("http") and full not in tried and full not in links:
                    links.append(full)
        for link in links[:5]:
            hit = detect_in_text(link)
            if hit:
                return {"ats": hit[0], "slug": hit[1], "careers_url": cand, "from": "link"}
        for link in links[:2]:
            if len(tried) >= max_pages + 2:
                break
            tried.append(link)
            try:
                r2 = http.get(link, ok404=True)
            except Blocked as b:
                status, note = "blocked", str(b)
                continue
            except Exception:  # noqa: BLE001
                continue
            hit = detect_in_text(r2.url) or detect_in_text(r2.text[:400000])
            if hit:
                return {"ats": hit[0], "slug": hit[1], "careers_url": link, "from": "link-page"}
            if "jibecdn.com" in r2.text[:400000]:
                return {"ats": "jibe", "slug": urlparse(r2.url).hostname, "careers_url": link, "from": "link-page"}
        if status != "blocked":
            status = "unknown"
    return {"ats": status, "slug": "", "careers_url": url or (cands[0] if cands else ""), "from": note}
