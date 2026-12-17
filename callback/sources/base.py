"""Row shape and text helpers shared by every source adapter."""
from __future__ import annotations

import html as _html
import re
import time
from datetime import datetime
from email.utils import parsedate_to_datetime
from typing import Any

ROW_KEYS = ("source", "company", "title", "location", "url", "apply_url", "posted_at", "description",
            "ats", "remote", "country", "req_id", "pay", "kind")
# The one candidate schema every adapter returns (make_row builds it):
#   source      adapter that found it (remotive, greenhouse:acme, jobbank, ...)
#   company, title, location, url, apply_url
#   posted_at   YYYY-MM-DD or None;  description  plain text, at most 6000 characters
#   ats         system behind the posting (greenhouse, workday, neogov, site, pasted, ...)
#   remote      True, False or None (unknown);  country  ISO-2 or None
#   req_id      the employer's requisition id when shown;  pay  free text as posted
#   kind        job | dispatch | agency | signal
# Optional extras some adapters add: closes_at, employment_type, union, direct_apply, family, lane.
KINDS = ("job", "dispatch", "agency", "signal")


def strip_html(raw: str | None) -> str:
    if not raw:
        return ""
    txt = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", raw)
    txt = re.sub(r"(?i)<br\s*/?>|</p>|</li>|</h\d>|</div>", "\n", txt)
    txt = re.sub(r"<[^>]+>", " ", txt)
    txt = _html.unescape(txt)
    txt = re.sub(r"[ \t\r\f\v]+", " ", txt)
    txt = re.sub(r"\n\s*\n+", "\n", txt)
    return txt.strip()


US_STATES = set("AL AK AZ AR CA CO CT DE FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY "
                "NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY DC".split())
CA_PROV = set("BC AB SK MB ON QC NB NS PE NL YT NT NU".split())
AU_STATES = set("NSW VIC QLD WA SA TAS ACT NT".split())
COUNTRY_WORDS = [
    ("CA", r"\bcanada\b|\bcanadian\b|british columbia|\balberta\b|\bontario\b|\bquebec\b|québec|\bmanitoba\b|"
           r"saskatchewan|nova scotia|new brunswick|newfoundland|\byukon\b|\bnunavut\b|\btoronto\b|\bvancouver\b|"
           r"\bmontreal\b|\bcalgary\b|\bedmonton\b|\bottawa\b|\bwinnipeg\b|\bhalifax\b"),
    ("GB", r"united kingdom|\bengland\b|\bscotland\b|\bwales\b|northern ireland|\blondon\b|\bmanchester\b|"
           r"\bbirmingham\b|\bleeds\b|\bglasgow\b|\bedinburgh\b|\bbristol\b|\bliverpool\b|\b(uk)\b"),
    ("AU", r"\baustralia\b|\bsydney\b|\bmelbourne\b|\bbrisbane\b|\bperth\b|\badelaide\b|\bcanberra\b"),
    ("US", r"united states|\busa\b|\bu\.s\.|\bnew york\b|\bcalifornia\b|\btexas\b|\bseattle\b|\bchicago\b|"
           r"\bboston\b|\bdenver\b|\batlanta\b|\bremote[ ,-]+us\b|\bus[ -]remote\b"),
    ("IE", r"\bireland\b|\bdublin\b"), ("NZ", r"new zealand|\bauckland\b|\bwellington\b"),
    ("DE", r"\bgermany\b|\bberlin\b|\bmunich\b"), ("IN", r"\bindia\b|\bbengaluru\b|\bbangalore\b|\bmumbai\b"),
]
ISO = {"united states": "US", "usa": "US", "us": "US", "canada": "CA", "ca": "CA", "united kingdom": "GB",
       "uk": "GB", "gb": "GB", "great britain": "GB", "australia": "AU", "au": "AU", "ireland": "IE",
       "new zealand": "NZ", "germany": "DE", "india": "IN"}


def norm_country(v: Any) -> str | None:
    if not v:
        return None
    s = str(v).strip().lower()
    return ISO.get(s) or (s.upper() if len(s) == 2 else None)


def infer_country(location: str, default: str | None = None) -> str | None:
    loc = location or ""
    for cc, rx in COUNTRY_WORDS:
        if re.search(rx, loc, re.I):
            return cc
    m = re.search(r",\s*([A-Z]{2,3})\b", loc)
    if m:
        code = m.group(1)
        if code in CA_PROV:
            return "CA"
        if code in US_STATES:
            return "US"
        if code in AU_STATES:
            return "AU"
    return default


def infer_remote(*texts: str | None) -> bool | None:
    blob = " ".join(t for t in texts if t).lower()
    if not blob:
        return None
    if re.search(r"\b(remote|work from home|wfh|telecommut\w*|virtual|anywhere)\b", blob):
        return True
    if re.search(r"\b(on-?site|in-office|in office)\b", blob):
        return False
    return None


def iso_date(val: Any) -> str | None:
    if val in (None, ""):
        return None
    if isinstance(val, (int, float)):
        ts = val / 1000 if val > 1e11 else val
        return time.strftime("%Y-%m-%d", time.gmtime(ts))
    s = str(val).strip()
    if re.match(r"^\d{4}-\d{2}-\d{2}", s):
        return s[:10]
    for fmt in ("%B %d, %Y", "%b %d, %Y", "%d %B %Y", "%d %b %Y", "%m/%d/%Y"):
        try:
            return datetime.strptime(s, fmt).strftime("%Y-%m-%d")
        except ValueError:
            pass
    try:
        return parsedate_to_datetime(s).strftime("%Y-%m-%d")
    except Exception:  # noqa: BLE001
        return None


def relative_date(txt: str | None, now: datetime | None = None) -> str | None:
    """'Posted 3 days ago', 'today', '30+ days ago', '2 weeks ago' -> YYYY-MM-DD."""
    from datetime import timedelta, timezone
    if not txt:
        return None
    now = now or datetime.now(timezone.utc)
    t = str(txt).lower()
    if "today" in t or "just posted" in t or re.search(r"\d+\s*(hour|minute)s?", t):
        return now.strftime("%Y-%m-%d")
    if "yesterday" in t:
        return (now - timedelta(days=1)).strftime("%Y-%m-%d")
    m = re.search(r"(\d+)\+?\s*(day|week|month)s?", t)
    if m:
        mult = {"day": 1, "week": 7, "month": 30}[m.group(2)]
        return (now - timedelta(days=int(m.group(1)) * mult)).strftime("%Y-%m-%d")
    return iso_date(txt)


def normalize(row: dict, source: str | None = None) -> dict:
    """Bring a row from anywhere (a plugin, a pasted JSON file) into the candidate schema."""
    r = dict(row or {})
    known = {k: r.pop(k) for k in list(r) if k in ROW_KEYS}
    return make_row(source or known.get("source") or "other", company=known.get("company") or "",
                    title=known.get("title") or "", url=known.get("url") or "", location=known.get("location") or "",
                    apply_url=known.get("apply_url"), posted_at=known.get("posted_at"),
                    description=known.get("description") or "", ats=known.get("ats"), remote=known.get("remote"),
                    country=known.get("country"), req_id=known.get("req_id"), pay=known.get("pay"),
                    kind=known.get("kind") or "job", **r)


REQ_TAIL = re.compile(r"\s*[-–|]?\s*(?:#|req(?:uisition)?\s*(?:id|#)?:?\s*)\s*[A-Z]{0,4}[-\d]{3,}[\w-]*\s*(?:\(req\s*id\))?\s*$"
                      r"|\s*\(req\s*id\)\s*$", re.I)


def clean_title(title: str | None) -> str:
    """'Clinical Lab Assistant - #2026-12232 (reqID)' -> 'Clinical Lab Assistant'. Requisition numbers stay in req_id."""
    t = re.sub(r"\s+", " ", title or "").strip()
    for _ in range(2):
        t = REQ_TAIL.sub("", t).strip(" -–|")
    return t or re.sub(r"\s+", " ", title or "").strip()


def make_row(source: str, *, company: str, title: str, url: str, location: str = "", apply_url: str | None = None,
             posted_at: Any = None, description: str = "", ats: str | None = None, remote: bool | None = None,
             country: str | None = None, req_id: Any = None, pay: str | None = None, kind: str = "job",
             default_country: str | None = None, **extra) -> dict:
    location = re.sub(r"\s+", " ", location or "").strip()
    desc = description or ""
    if re.search(r"<[a-zA-Z/!]|&[a-zA-Z#0-9]+;", desc):
        desc = strip_html(desc)
    if remote is None:
        remote = infer_remote(location, title)
    row = {
        "source": source,
        "company": (company or "").strip(),
        "title": clean_title(title),
        "location": location,
        "url": url or "",
        "apply_url": apply_url or url or "",
        "posted_at": iso_date(posted_at),
        "description": desc[:6000],
        "ats": ats or source,
        "remote": remote,
        "country": norm_country(country) or infer_country(location, default_country),
        "req_id": str(req_id) if req_id not in (None, "") else None,
        "pay": pay or None,
        "kind": kind if kind in KINDS else "job",
    }
    row.update({k: v for k, v in extra.items() if k not in row})
    return row
