"""Hiring signals: employers likely to hire soon, before a posting exists (`employers signals`).

Two kinds, both rows with kind = "signal" (never scored as jobs; they feed /outreach and the employer list):
- news: funding rounds and new offices or expansions, read from public RSS feeds (search.yaml `signals.feeds`,
  else a small default per country), kept when the headline names the person's places or countries;
- growth: an employer that posted 3 or more new roles in 14 days in the person's own search results
  (me/runs/<date>/raw.json), counted locally, nothing fetched.

    rows, report = collect(cfg, http, runs_dir, days=30)
"""
from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import urlparse

from .base import iso_date, make_row, strip_html

DEFAULT_FEEDS = {
    "US": ["https://techcrunch.com/category/venture/feed/"],
    "CA": ["https://betakit.com/feed/"],
    "*": ["https://techcrunch.com/category/venture/feed/"],
}
FUNDING = re.compile(r"\b(raises?|raised|secures?|secured|closes?|closed|lands?|bags?)\b.{0,60}?"
                     r"(\$|€|£|usd|cad|\bseries [a-f]\b|\bseed\b|\bpre-seed\b|\bfunding\b|\bround\b|\bmillion\b|\bbillion\b)"
                     r"|\bseries [a-f] (round|funding)\b|\bfunding round\b", re.I)
EXPAND = re.compile(r"\b(opens?|opening|launch(es)?|expands?|expanding|expansion)\b.{0,50}?"
                    r"\b(office|hq|headquarters|hub|location|plant|facility|warehouse|store|studio|campus)\b"
                    r"|\bnew (office|hq|headquarters|hub|facility|plant|warehouse)\b|\bhiring spree\b|\bto hire \d+", re.I)
VERB = re.compile(r"\s+(raises?|raised|secures?|secured|closes?|closed|lands?|bags?|opens?|launches|expands?|announces?|"
                  r"to open|to hire|is opening|has raised|plans)\b", re.I)


def parse_feed(xml_text: str) -> list[dict]:
    try:
        root = ET.fromstring(xml_text.encode("utf-8"))
    except ET.ParseError:
        return []
    out = []
    for it in root.iter("item"):
        out.append({"title": strip_html(it.findtext("title") or ""), "link": (it.findtext("link") or "").strip(),
                    "date": iso_date(it.findtext("pubDate")), "summary": strip_html(it.findtext("description") or "")[:600]})
    ns = "{http://www.w3.org/2005/Atom}"
    for e in root.iter(ns + "entry"):
        link = e.find(ns + "link")
        out.append({"title": strip_html(e.findtext(ns + "title") or ""), "link": link.get("href", "") if link is not None else "",
                    "date": iso_date((e.findtext(ns + "updated") or e.findtext(ns + "published") or "")[:10]),
                    "summary": strip_html(e.findtext(ns + "summary") or "")[:600]})
    return out


def kind_of(text: str) -> str | None:
    if FUNDING.search(text or ""):
        return "funding"
    if EXPAND.search(text or ""):
        return "expansion"
    return None


def company_from_title(title: str) -> str:
    """'Acme Robotics raises $12M Series A' -> 'Acme Robotics'. Empty when the headline does not lead with a name."""
    t = re.sub(r"^(exclusive|scoop|breaking)\s*[:|-]\s*", "", (title or "").strip(), flags=re.I)
    m = VERB.search(t)
    if not m or m.start() == 0:
        return ""
    name = t[: m.start()].strip(" ,:-'\"")
    name = re.sub(r"^.*?(startup|company|firm|platform|maker|provider)\s+", "", name, flags=re.I) if len(name.split()) > 5 else name
    return name if 1 <= len(name.split()) <= 5 else ""


def _place_words(cfg: dict) -> list[str]:
    words = []
    for p in cfg.get("places") or []:
        for k in ("center", "label"):
            v = str((p or {}).get(k) or "")
            words += [w.strip() for w in re.split(r"[,/]", v) if len(w.strip()) > 2]
    for cc in cfg.get("countries") or []:
        words.append({"US": "United States", "CA": "Canada", "GB": "United Kingdom", "AU": "Australia"}.get(cc, cc))
    return sorted(set(words))


def in_region(text: str, words: list[str]) -> bool:
    if not words:
        return True
    return any(re.search(r"\b" + re.escape(w) + r"\b", text or "", re.I) for w in words)


def news(cfg: dict, http, days: int = 30, today: date | None = None) -> tuple[list[dict], dict]:
    today = today or date.today()
    since = (today - timedelta(days=days)).isoformat()
    sc = cfg.get("signals") or {}
    feeds = list(sc.get("feeds") or [])
    if not feeds:
        for cc in (cfg.get("countries") or ["*"]):
            feeds += [f for f in DEFAULT_FEEDS.get(cc, DEFAULT_FEEDS["*"]) if f not in feeds]
    words = list(sc.get("places") or []) or _place_words(cfg)
    rows, report = [], {}
    for url in feeds:
        name = f"signals:{urlparse(url).netloc}"
        try:
            items = parse_feed(http.get(url, check_bot=False).text)
            status, note = "ok", ""
        except Exception as e:  # noqa: BLE001  (Blocked is never retried; the next run tries again)
            items, status, note = [], ("blocked" if type(e).__name__ == "Blocked" else "error"), str(e)[:200]
        kept = 0
        for it in items:
            text = f"{it['title']} {it['summary']}"
            k = kind_of(text)
            if not k or (it.get("date") and it["date"] < since) or not in_region(text, words):
                continue
            co = company_from_title(it["title"])
            if not co:
                continue
            rows.append(make_row(name, company=co, title=f"(no posting) {k}: {it['title'][:140]}", url=it["link"],
                                 posted_at=it.get("date"), description=it["summary"], ats="signal", kind="signal"))
            kept += 1
        report[name] = {"found": len(items), "kept": kept, "status": status, "note": note}
    return rows, report


def growth(runs_dir: Path, days: int = 14, min_new: int = 3, today: date | None = None) -> list[dict]:
    """Employers with min_new or more new postings in the last `days` days of the person's own results."""
    today = today or date.today()
    since = (today - timedelta(days=days)).isoformat()
    seen: dict[str, dict] = {}
    for raw in sorted(Path(runs_dir).glob("*/raw.json")):
        if raw.parent.name < since:
            continue
        try:
            rows = json.loads(raw.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for r in rows:
            co = (r.get("company") or "").strip()
            if not co or r.get("kind") == "signal":
                continue
            when = r.get("posted_at") or raw.parent.name
            if when and when < since:
                continue
            s = seen.setdefault(co.lower(), {"company": co, "urls": set(), "titles": []})
            if r.get("url") not in s["urls"]:
                s["urls"].add(r.get("url"))
                s["titles"].append(r.get("title") or "")
    out = []
    for s in seen.values():
        n = len(s["urls"])
        if n >= min_new:
            out.append(make_row("signals:growth", company=s["company"], title=f"(no posting) growth: {n} new roles in {days} days",
                                url="", posted_at=today.isoformat(), description="; ".join(s["titles"][:8]), ats="signal",
                                kind="signal"))
    return sorted(out, key=lambda r: r["company"].lower())


def collect(cfg: dict, http, runs_dir: Path, days: int = 30) -> tuple[list[dict], dict]:
    rows, report = news(cfg, http, days)
    g = growth(runs_dir)
    report["signals:growth"] = {"found": len(g), "kept": len(g), "status": "ok", "note": "from your own search results"}
    return rows + g, report
