"""ATS quirks as data (quirks.json, mirrored in playbook 08). The filler asks this module what to expect
from a form before and after it reads the page.

    q = quirks.for_url(url, ats_hint)   -> {"ats": "workday", "multi_step": True, ...}
"""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

DATA = Path(__file__).with_name("quirks.json")


@lru_cache(maxsize=1)
def load() -> dict:
    data = json.loads(DATA.read_text(encoding="utf-8"))
    data.pop("_about", None)
    return data


def generic() -> dict:
    return dict(load().get("_generic") or {})


def detect(url: str | None, hint: str | None = None) -> str:
    """ATS family name for a URL, or the hint when the URL says nothing; '' when unknown."""
    data = load()
    h = (hint or "").strip().lower()
    for name, q in data.items():
        if name.startswith("_"):
            continue
        if url and q.get("hosts") and re.search(q["hosts"], url, re.I):
            return name
    return h if h in data else ""


def for_url(url: str | None, hint: str | None = None) -> dict:
    """Merged quirks: generic defaults overlaid by the ATS's own entry. Always has 'ats' and 'notes'."""
    name = detect(url, hint)
    q = generic()
    own = dict(load().get(name) or {})
    for k, v in own.items():
        if k == "closed_signals" and q.get(k):
            v = f"{q[k]}|{v}"
        q[k] = v
    q["ats"] = name
    q.setdefault("notes", "")
    return q


def form_url(url: str | None, q: dict) -> str | None:
    """The form's own address, for systems whose posting opens it over the page; None when the address is not a posting of that shape."""
    rx, to = q.get("form_url") or (None, "")
    return re.sub(rx, to, url) if rx and url and re.search(rx, url) else None


def note(ats: str | None) -> str:
    return (load().get((ats or "").lower()) or {}).get("notes", "")


def iframe_target(frames: list[str], q: dict) -> str | None:
    """The iframe URL to open directly when the form lives in a frame (Greenhouse, iCIMS, Paycor)."""
    pats = [q.get("iframe_hosts")] if q.get("iframe_hosts") else []
    if not pats:
        pats = [v["iframe_hosts"] for k, v in load().items() if not k.startswith("_") and v.get("iframe_hosts")]
    for src in frames or []:
        if not src or src.startswith(("about:", "javascript:")):
            continue
        for p in pats:
            if re.search(p, src, re.I):
                return src
    return None


def is_closed(url: str, text: str, q: dict) -> bool:
    pat = q.get("closed_signals")
    if not pat:
        return False
    return bool(re.search(pat, url or "", re.I) or re.search(pat, (text or "")[:3000], re.I))


def next_re(q: dict) -> re.Pattern:
    return re.compile(q.get("next_buttons") or generic().get("next_buttons") or r"^(next|continue)$", re.I)
