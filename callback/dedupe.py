"""Dedupe keys: one role is one row, however many boards carry it."""
from __future__ import annotations

import re
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

STOP = {"inc", "inc.", "ltd", "llc", "corp", "corporation", "company", "co", "limited", "plc", "the", "group", "gmbh"}
TRACKING = re.compile(r"^(utm_|gh_src|source|ref|src|lever-|trk|refid|tracking|fbclid|gclid)", re.I)


def norm_company(name: str) -> str:
    toks = [t for t in re.split(r"[^a-z0-9]+", (name or "").lower()) if t and t not in STOP]
    return " ".join(toks)


def norm_title(title: str) -> str:
    t = (title or "").lower()
    t = re.sub(r"\(.*?\)|\[.*?\]", " ", t)
    t = re.sub(r"\b(sr|snr)\b\.?", "senior", t)
    t = re.sub(r"\b(jr)\b\.?", "junior", t)
    t = re.sub(r"\b(i{1,3}|iv|[1-4])$", " ", t.strip())
    t = re.sub(r"\s+-\s+.*$", " ", t)  # "Title - City" suffixes
    return " ".join(re.split(r"[^a-z0-9+#]+", t)).strip()


def key(company: str, title: str) -> str:
    return f"{norm_company(company)}|{norm_title(title)}"


def canonical_url(url: str) -> str:
    if not url:
        return ""
    p = urlparse(url.strip())
    q = [(k, v) for k, v in parse_qsl(p.query) if not TRACKING.match(k)]
    return urlunparse((p.scheme.lower(), p.netloc.lower(), p.path.rstrip("/"), "", urlencode(q), ""))


def dedupe(rows: list[dict]) -> list[dict]:
    """Keep the earliest-posted copy of each role; remember the other sources on it."""
    best: dict[str, dict] = {}
    for r in rows:
        k = key(r.get("company", ""), r.get("title", ""))
        if not k.strip("|"):
            continue
        r = dict(r)
        r["dedupe_key"] = k
        cur = best.get(k)
        if cur is None:
            r.setdefault("also_on", [])
            best[k] = r
            continue
        other = r.get("source")
        if other and other != cur.get("source") and other not in cur["also_on"]:
            cur["also_on"].append(other)
        if r.get("posted_at") and (not cur.get("posted_at") or r["posted_at"] < cur["posted_at"]):
            r["also_on"] = cur["also_on"] + ([cur.get("source")] if cur.get("source") not in cur["also_on"] else [])
            best[k] = r
        if not cur.get("description") and r.get("description"):
            best[k]["description"] = r["description"]
    return list(best.values())
