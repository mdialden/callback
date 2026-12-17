"""Detect an employer's ATS (and its board slug) from a careers URL or page."""
from __future__ import annotations

import re
from urllib.parse import urljoin

PATTERNS: list[tuple[str, re.Pattern, object]] = [
    ("workday", re.compile(r"https?://([a-z0-9-]+)\.(wd\d+)\.myworkdayjobs\.com/(?:[a-z]{2}-[A-Z]{2}/)?([A-Za-z0-9_.-]+)", re.I),
     lambda m: f"{m.group(1).lower()}|{m.group(2).lower()}|{m.group(3)}"),
    ("greenhouse", re.compile(r"(?:boards|job-boards)(?:\.eu)?\.greenhouse\.io/(?:embed/job_board(?:/js)?\?for=)?([A-Za-z0-9_-]+)", re.I),
     lambda m: m.group(1).lower()),
    ("greenhouse", re.compile(r"boards-api\.greenhouse\.io/v1/boards/([A-Za-z0-9_-]+)", re.I), lambda m: m.group(1).lower()),
    ("lever", re.compile(r"jobs\.lever\.co/([A-Za-z0-9_.-]+)", re.I), lambda m: m.group(1).lower()),
    ("ashby", re.compile(r"jobs\.ashbyhq\.com/([A-Za-z0-9_.%-]+)", re.I), lambda m: m.group(1)),
    ("smartrecruiters", re.compile(r"(?:careers|jobs)\.smartrecruiters\.com/([A-Za-z0-9_-]+)", re.I), lambda m: m.group(1)),
    ("workable", re.compile(r"apply\.workable\.com/(?:api/v\d/accounts/)?([A-Za-z0-9_-]+)", re.I), lambda m: m.group(1).lower()),
    ("recruitee", re.compile(r"https?://([a-z0-9-]+)\.recruitee\.com", re.I), lambda m: m.group(1).lower()),
    ("teamtailor", re.compile(r"https?://([a-z0-9-]+)\.teamtailor\.com", re.I), lambda m: m.group(1).lower()),
    ("bamboohr", re.compile(r"https?://([a-z0-9-]+)\.bamboohr\.com", re.I), lambda m: m.group(1).lower()),
    ("pinpoint", re.compile(r"https?://([a-z0-9-]+)\.pinpointhq\.com", re.I), lambda m: m.group(1).lower()),
    ("breezy", re.compile(r"https?://([a-z0-9-]+)\.breezy\.hr", re.I), lambda m: m.group(1).lower()),
    ("jobvite", re.compile(r"jobs\.jobvite\.com/(?:careers/)?([A-Za-z0-9_-]+)", re.I), lambda m: m.group(1).lower()),
    ("icims", re.compile(r"https?://((?:careers-|jobs-)?[a-z0-9-]+)\.icims\.com", re.I), lambda m: m.group(1).lower()),
    ("dayforce", re.compile(r"jobs\.dayforcehcm\.com/(?:[a-z]{2}-[A-Z]{2}/)?([A-Za-z0-9_-]+)/([A-Za-z0-9_-]+)", re.I),
     lambda m: f"{m.group(1).lower()}|{m.group(2)}"),
    ("neogov", re.compile(r"governmentjobs\.com/careers/([A-Za-z0-9_-]+)", re.I), lambda m: m.group(1).lower()),
    ("taleo", re.compile(r"https?://([a-z0-9-]+)\.taleo\.net", re.I), lambda m: m.group(1).lower()),
    ("successfactors", re.compile(r"https?://(career\d*\.successfactors\.(?:com|eu))", re.I), lambda m: m.group(1)),
    ("adp", re.compile(r"workforcenow\.adp\.com/[^\"' ]*?cid=([0-9a-f-]{36})", re.I), lambda m: m.group(1)),
    ("ukg", re.compile(r"recruiting2?\.ultipro\.(?:com|ca)/([A-Z0-9]+)/JobBoard/([0-9a-f-]{36})", re.I),
     lambda m: f"{m.group(1)}|{m.group(2)}"),
    ("jazzhr", re.compile(r"https?://([a-z0-9-]+)\.applytojob\.com", re.I), lambda m: m.group(1).lower()),
]
BAD_SLUGS = {"embed", "api", "v1", "jobs", "careers", "job_board", "static", "assets", "www", "app", "js"}
CAREER_LINK = re.compile(r"""href=["']([^"'#]+)["'][^>]*>([^<]{0,80})""", re.I)
CAREER_WORD = re.compile(r"career|jobs|join[- ]?(us|our)|work[- ]with[- ]us|opportunit|employment|hiring|vacanc", re.I)


def detect_in_text(text: str) -> tuple[str, str] | None:
    for ats, rx, slug in PATTERNS:
        for m in rx.finditer(text or ""):
            s = slug(m)
            if s and s.split("|")[0].lower() not in BAD_SLUGS:
                return ats, s
    return None


def detect(url: str, http=None) -> dict:
    """{'ats', 'slug', 'from'}; ats is 'unknown' or 'blocked' when it cannot tell."""
    hit = detect_in_text(url)
    if hit:
        return {"ats": hit[0], "slug": hit[1], "from": "url"}
    if http is None:
        return {"ats": "unknown", "slug": "", "from": "url"}
    from ..http import Blocked
    try:
        page = http.get(url).text
    except Blocked as b:
        return {"ats": "blocked", "slug": "", "from": str(b)}
    except Exception as e:  # noqa: BLE001
        return {"ats": "unknown", "slug": "", "from": f"error: {type(e).__name__}"}
    hit = detect_in_text(page)
    if hit:
        return {"ats": hit[0], "slug": hit[1], "from": "page"}
    for href, label in CAREER_LINK.findall(page)[:200]:
        if CAREER_WORD.search(href) or CAREER_WORD.search(label):
            hit = detect_in_text(urljoin(url, href))
            if hit:
                return {"ats": hit[0], "slug": hit[1], "from": "link"}
    return {"ats": "unknown", "slug": "", "from": "page"}
