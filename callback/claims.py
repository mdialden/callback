"""Claims check: every line written about the person must trace to their record.

check(text, rec, facts, posting="", target_company="") -> list[Finding]
claims_table(lines, rec) -> rows of (line, source, verdict) for claims.md

Rules: placeholder, number, years, title, school, never_mention, posting_only (a skill or keyword
taken from the posting that the record does not back), employer_claim (a claim about the target
employer without a cited source), filler (warn only).
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from datetime import date

from .profile import Record

STOP = set("a an the and or of to in on for with at by from as is are was were be been it its this that these those your you "
           "i my me we our their they he she his her them into over under than then so such very more most also not no "
           "per via within across about after before during while where when who whom which what how all any each every".split())
FILLER = re.compile(r"\b(passionate|synergy|rockstar|ninja|guru|results-driven|go-getter|thought leader|world-class|"
                    r"dynamic self-starter|proven track record of excellence)\b", re.I)
COMMON = set("experience education skills summary certifications licences licenses languages role roles team work working "
             "years year months present dear hiring sincerely regards applying position company job opportunity "
             "conversation welcome start".split())
PLACEHOLDER = re.compile(r"\[[^\]]{1,60}\]|\{\{[^}]+\}\}|<(?:your|name|phone|email|company|title)[^>]*>|\(adjust[^)]*\)|\bTBD\b|\bXX+\b", re.I)


@dataclass
class Finding:
    rule: str
    severity: str  # error | warn
    match: str
    message: str


def tokens(s: str) -> list[str]:
    return [t for t in re.split(r"[^a-z0-9+#%.]+", (s or "").lower()) if t and t not in STOP and len(t) > 1]


def record_blob(rec: Record) -> str:
    parts = list(rec.lines)
    for group in (rec.education, rec.certs, rec.skills, rec.languages):
        for item in group or []:
            if isinstance(item, dict):
                parts.append(" ".join(str(v) for v in item.values()))
    parts += [rec.summary or "", rec.field_plain or "", " ".join(rec.titles_held or [])]
    return " \n".join(parts).lower()


def numbers_in(s: str) -> list[str]:
    out = []
    for m in re.finditer(r"(?<![\w/])(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)(\s?%|\s?k\b)?", s):
        n = m.group(1).replace(",", "")
        if re.fullmatch(r"(19|20)\d{2}", n):
            continue  # years in dates
        out.append(n + (m.group(2) or "").strip().lower())
    return out


def years_in_record(rec: Record, today: date | None = None) -> float:
    today = today or date.today()
    total = 0.0
    for j in rec.jobs:
        def ym(s):
            m = re.match(r"(\d{1,2})/(\d{4})", s or "")
            if m:
                return int(m.group(2)) * 12 + int(m.group(1))
            if re.match(r"present|current", s or "", re.I):
                return today.year * 12 + today.month
            m = re.match(r"(\d{4})", s or "")
            return int(m.group(1)) * 12 + 1 if m else None
        a, b = ym(j.start), ym(j.end)
        if a and b and b >= a:
            total += (b - a) / 12
    return round(total, 1)


def check(text: str, rec: Record, facts: dict | None = None, posting: str = "", target_company: str = "",
          headline: str = "", cited: bool = False, today: date | None = None,
          extra_text: str = "") -> list[Finding]:
    """extra_text: other things the person told us (answers.yaml) whose numbers may appear (start dates, contact)."""
    facts = facts or {}
    out: list[Finding] = []
    blob = record_blob(rec)
    allowed_nums = {str(n.get("value") if isinstance(n, dict) else n).replace(",", "").lower() for n in facts.get("allowed_numbers") or []}
    contact_nums = set(numbers_in(extra_text))
    for v in rec.contact.values():
        contact_nums.update(numbers_in(str(v)))
    for m in PLACEHOLDER.finditer(text):
        out.append(Finding("placeholder", "error", m.group(0), "placeholder left in the document; fill it from the record or ask"))
    rec_nums = set(numbers_in(blob))
    for n in numbers_in(text):
        base = n.rstrip("%k").strip()
        if n in rec_nums or base in {x.rstrip('%k') for x in rec_nums} or n in allowed_nums or n in contact_nums:
            continue
        if len(base) >= 5 and base.isdigit():  # phone or postal fragments
            continue
        out.append(Finding("number", "error", n, "number not found in the record or allowed facts"))
    have = years_in_record(rec, today)
    for m in re.finditer(r"(\d{1,2})\+?\s*years?", text, re.I):
        if float(m.group(1)) > have + 0.5:
            out.append(Finding("years", "error", m.group(0), f"record dates support about {have} years"))
    held = [t.lower() for t in rec.titles_held]
    if headline and held and not any(h and (h in headline.lower() or headline.lower() in h) for h in held):
        field_plain = (rec.field_plain or "").lower()
        if not field_plain or field_plain not in headline.lower():
            out.append(Finding("title", "error", headline, "headline is not a title held or the field in plain words"))
    for m in re.finditer(r"\b(?:as an?|as the|my role as|worked as)\s+([A-Z][\w&/ -]{3,60})", text):
        t = m.group(1).strip().lower()
        if held and not any(t.startswith(h[: max(6, len(h) // 2)]) or h.startswith(t) for h in held):
            out.append(Finding("title", "error", m.group(1), "title not held"))
    schools = [str(e.get("school", "")).lower() for e in rec.education]
    for m in re.finditer(r"\b([A-Z][\w.&'-]+(?:\s+[A-Z][\w.&'-]+){0,5}\s+(?:University|College|Institute|Polytechnic|School))\b", text):
        if not any(s and (s in m.group(1).lower() or m.group(1).lower() in s) for s in schools):
            out.append(Finding("school", "error", m.group(1), "school not in the record"))
    for name in list(rec.never_mention) + list(facts.get("never_mention") or []):
        n = str(name).strip()
        if n and len(n) > 2 and re.search(re.escape(n), text, re.I):
            out.append(Finding("never_mention", "error", n, "a name you said must never appear"))
    if posting:
        post_toks = set(tokens(posting))
        rec_toks = set(tokens(blob)) | set(tokens(extra_text))
        for tok in sorted(set(tokens(text)) - rec_toks):
            if tok in post_toks and not tok.isdigit() and len(tok) > 3 and tok not in COMMON and tok not in tokens(target_company):
                out.append(Finding("posting_only", "error", tok, "word comes from the posting, not the record; remove it or ask"))
    if target_company and not cited:
        for sent in re.split(r"(?<=[.!?])\s+", text):
            if re.search(re.escape(target_company), sent, re.I) and re.search(r"\b(is|are|has|have|leads?|leading|known|growing|recent|launched|award)\b", sent, re.I):
                out.append(Finding("employer_claim", "warn", sent[:100], "claim about the employer: cite a public source or cut it"))
    for m in FILLER.finditer(text):
        out.append(Finding("filler", "warn", m.group(0), "filler word"))
    return out


def best_source(line: str, rec: Record) -> tuple[str, float]:
    want = set(tokens(line))
    if not want:
        return "", 1.0
    best, score = "", 0.0
    for src in rec.lines:
        have = set(tokens(src))
        if not have:
            continue
        s = len(want & have) / len(want)
        if s > score:
            best, score = src, s
    return best, score


def claims_table(lines: list[str], rec: Record, threshold: float = 0.6) -> list[dict]:
    rows = []
    for ln in lines:
        ln = ln.strip()
        if not ln:
            continue
        src, s = best_source(ln, rec)
        rows.append({"line": ln, "source": src, "match": round(s, 2), "verdict": "ok" if s >= threshold else "no source: cut or ask"})
    return rows


def as_dicts(findings: list[Finding]) -> list[dict]:
    return [asdict(f) for f in findings]
