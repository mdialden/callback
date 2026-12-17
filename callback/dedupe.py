"""Dedupe keys: one role is one row, however many boards carry it.

key(company, title)        exact key "company|title" after normalising both
fuzzy_same(a, b)           same role under a slightly different spelling ("Acme" vs "Acme Inc.",
                           "Sr." vs "Senior", "(Remote)" vs "- Remote")
canonical_url(url)         URL without tracking parameters, for URL-level dedupe
dedupe(rows)               keep the earliest-posted copy of each role and note the other sources
"""
from __future__ import annotations

import difflib
import re
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

STOP = {"inc", "inc.", "ltd", "llc", "llp", "corp", "corporation", "company", "co", "limited", "plc", "the", "group", "gmbh",
        "ulc", "lp", "pty", "sa", "ag", "bv"}
TRACKING = re.compile(r"^(utm_|gh_src|source|ref|src|lever-|trk|refid|tracking|fbclid|gclid|mc_|_hs)", re.I)
ABBREV = [(r"\b(sr|snr)\b\.?", "senior"), (r"\bjr\b\.?", "junior"), (r"\bmgr\b\.?", "manager"), (r"\basst\b\.?", "assistant"),
          (r"\bcoord\b\.?", "coordinator"), (r"\btech\b\.?(?!\w)", "technician"), (r"\badmin\b\.?", "administrative"),
          (r"\brep\b\.?", "representative"), (r"\bsupv?\b\.?", "supervisor"), (r"&", " and ")]
MODE_WORDS = r"\b(remote|hybrid|on-?site|in[- ]office|full[- ]time|part[- ]time|temporary|permanent|casual|contract)\b"


def norm_company(name: str) -> str:
    n = re.sub(r"\(.*?\)", " ", (name or "").lower())
    toks = [t for t in re.split(r"[^a-z0-9]+", n) if t and t not in STOP]
    return " ".join(toks)


company_key = norm_company


def norm_title(title: str) -> str:
    t = (title or "").lower()
    t = re.sub(r"\(.*?\)|\[.*?\]|\*.*?\*", " ", t)
    for pat, rep in ABBREV:
        t = re.sub(pat, rep, t)
    t = re.sub(r"\s+[-|–—]\s+.*$", " ", t)  # "Title - City" / "Title | Remote" suffixes
    t = re.sub(MODE_WORDS, " ", t)
    t = re.sub(r"\b(i{1,3}|iv|[1-4])\s*$", " ", t.strip())
    return " ".join(x for x in re.split(r"[^a-z0-9+#]+", t) if x).strip()


def key(company: str, title: str) -> str:
    return f"{norm_company(company)}|{norm_title(title)}"


def role_key(k: str) -> str:
    """First two parts of a key (older keys may carry a location part)."""
    return "|".join(str(k or "").split("|")[:2])


def fuzzy_same(a_company: str, a_title: str, b_company: str, b_title: str, ratio: float = 0.8) -> bool:
    ca, cb = norm_company(a_company).replace(" ", ""), norm_company(b_company).replace(" ", "")
    if not ca or not cb:
        return False
    if not (ca == cb or (len(ca) > 4 and len(cb) > 4 and (ca.startswith(cb) or cb.startswith(ca)))):
        return False
    ta, tb = norm_title(a_title), norm_title(b_title)
    return ta == tb or difflib.SequenceMatcher(None, ta, tb).ratio() >= ratio


def canonical_url(url: str) -> str:
    if not url:
        return ""
    p = urlparse(url.strip())
    q = [(k, v) for k, v in parse_qsl(p.query) if not TRACKING.match(k)]
    return urlunparse((p.scheme.lower(), p.netloc.lower().removeprefix("www."), p.path.rstrip("/"), "", urlencode(q), ""))


def dedupe(rows: list[dict]) -> list[dict]:
    """Keep the earliest-posted copy of each role; remember the other sources on it."""
    best: dict[str, dict] = {}
    by_url: dict[str, str] = {}
    for r in rows:
        k = key(r.get("company", ""), r.get("title", ""))
        if not k.strip("|"):
            continue
        u = canonical_url(r.get("url", ""))
        if u and u in by_url and by_url[u] in best:
            k = by_url[u]
        r = dict(r)
        r["dedupe_key"] = k
        cur = best.get(k)
        if cur is None:
            r.setdefault("also_on", [])
            best[k] = r
            if u:
                by_url[u] = k
            continue
        other = r.get("source")
        if other and other != cur.get("source") and other not in cur["also_on"]:
            cur["also_on"].append(other)
        if r.get("posted_at") and (not cur.get("posted_at") or r["posted_at"] < cur["posted_at"]):
            r["also_on"] = cur["also_on"] + ([cur.get("source")] if cur.get("source") and cur.get("source") not in cur["also_on"] else [])
            if r.get("source") in r["also_on"]:
                r["also_on"].remove(r["source"])
            if not r.get("description") and cur.get("description"):
                r["description"] = cur["description"]
            best[k] = r
        elif not cur.get("description") and r.get("description"):
            cur["description"] = r["description"]
    return list(best.values())
