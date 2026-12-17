"""Claims check: every line written about the person must trace to their record and facts.yaml.

check(text, rec, facts, posting="", target_company="", headline="", cited=False, today=None,
      extra_text="", research="", industry="") -> list[Finding]
claims_table(lines, rec) -> rows of (line, source, verdict) for claims.md
summarize(findings) -> {"ok", "errors", "warnings", "by_rule"}

Everything person-specific comes from data: record.md and facts.yaml (titles_held, years_experience,
allowed_numbers, schools, credentials, never_mention, employer_conflicts, forbidden_claims,
warn_phrases). Nothing about any one person is written in this file.

Rules (severity error unless noted):
  placeholder     [Company], {{name}}, TBD left in the text
  number          a number or metric not in the record, allowed_numbers, the cited research or contact details
  years           years of experience above what the record dates (or facts.years_experience) support
  title           a headline or self-title the person has not held
  school          a school or degree that is not in the record
  credential      "certified/licensed/registered X" that is not in the record or facts.credentials
  never_mention   a client, colleague or employer name the person said must never appear
  forbidden       a phrase listed in facts.forbidden_claims
  conflict        the target is on facts.employer_conflicts, or the current employer is named to a conflicting target
  posting_only    a skill or keyword taken from the posting that the record does not back
  unsourced       "studies show", "3-5x more interviews" and other stats without a link on the same line
  employer_claim  a claim about the target employer with no cited source (error for "I noticed your site..."
                  style observations that the research does not back; warn otherwise)
  filler          filler words and facts.warn_phrases (warn)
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
                    r"dynamic self-starter|proven track record of excellence|game[- ]changer|leverag(e|ing) synergies)\b", re.I)
COMMON = set("experience education skills summary certifications licences licenses languages role roles team work working "
             "years year months present dear hiring sincerely regards applying position company job opportunity "
             "conversation welcome start would could should will shall might must have has had does make made help like "
             "look looking forward thank thanks offer able weeks week days hold held from".split())
PLACEHOLDER = re.compile(r"\[[^\]]{1,60}\]|\{\{[^}]+\}\}|<(?:your|name|phone|email|company|title)[^>]*>|\(adjust[^)]*\)|\bTBD\b|\bXX+\b", re.I)
NUMBER_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
                "eleven": 11, "twelve": 12, "fifteen": 15, "twenty": 20}

_URL_RX = re.compile(r"(?:https?://|www\.)\S+|\b[\w.-]+\.(?:com|ca|io|ai|org|net|co|app|dev|uk|au)(?:/\S*)?\b", re.I)
_EMAIL_RX = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
_PHONE_RX = re.compile(r"\+?\d{0,2}[\s.-]?\(?\b\d{3}\)?[\s.-]\d{3}[\s.-]\d{4}\b")
_DATE_RX = re.compile(
    r"\b(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?\s+(?:\d{1,2},?\s+)?(?:19|20)\d{2}\b"
    r"|\b(?:19|20)\d{2}\s*[-–]\s*(?:(?:19|20)\d{2}|present)\b|\b(?:19|20)\d{2}-\d{2}-\d{2}\b|\b\d{1,2}/(?:19|20)\d{2}\b|\b\d{1,2}:\d{2}\b",
    re.I)
OBSERVATION_RX = re.compile(
    r"\b(I (?:noticed|saw|spotted|checked|found|looked|reviewed|ran (?:a |an )?(?:quick )?(?:check|audit|scan|test))|"
    r"when I checked|before applying I|your (?:site|website|homepage|home page|landing page|funnel|pricing page|blog|ads?|reviews?|menu)|"
    r"(?:is|are) (?:missing|not firing|absent|broken)|returns (?:a )?404)\b", re.I)
CLAIM_VERBS = re.compile(r"\b(is|are|has|have|leads?|leading|known|growing|grew|recent(ly)?|launched|award\w*|ranked|largest|top|"
                         r"best|fastest|expanding|raised|acquired)\b", re.I)


@dataclass
class Finding:
    rule: str
    severity: str  # error | warn
    match: str
    message: str


def _stem(w: str) -> str:
    """A rough word stem, so plurals and -ed/-ing forms of a record word count as that word."""
    for suf in ("ies", "ing", "ed", "es", "s"):
        if len(w) > len(suf) + 3 and w.endswith(suf):
            return w[: -len(suf)] + ("y" if suf == "ies" else "")
    return w


def _forms(w: str) -> set[str]:
    """Simple other forms of a word: samples -> sample, boxes -> box, duties -> duty."""
    out = {w}
    if w.endswith("ies") and len(w) > 4:
        out.add(w[:-3] + "y")
    if w.endswith("es") and len(w) > 4:
        out.add(w[:-2])
    if w.endswith("s") and len(w) > 3:
        out.add(w[:-1])
    return out


def tokens(s: str) -> list[str]:
    out = (t.strip(".") for t in re.split(r"[^a-z0-9+#%.]+", (s or "").lower()))
    return [t for t in out if t and t not in STOP and len(t) > 1]


def _list(v) -> list:
    if v in (None, ""):
        return []
    return v if isinstance(v, list) else [v]


def _vals(item) -> str:
    if isinstance(item, dict):
        return " ".join(str(v) for v in item.values() if v not in (None, ""))
    return str(item or "")


def record_blob(rec: Record) -> str:
    parts = list(rec.lines)
    for group in (rec.education, rec.certs, rec.skills, rec.languages):
        for item in group or []:
            if isinstance(item, dict):
                parts.append(" ".join(str(v) for v in item.values()))
    parts += [rec.summary or "", rec.field_plain or "", " ".join(rec.titles_held or [])]
    return " \n".join(parts).lower()


def scrub(text: str) -> str:
    """Blank out URLs, emails, phones and dates so their digits are not read as claims."""
    for r in (_EMAIL_RX, _URL_RX, _PHONE_RX, _DATE_RX):
        text = r.sub(lambda m: " " * len(m.group(0)), text)
    return text


def numbers_in(s: str) -> list[str]:
    out = []
    for m in re.finditer(r"(?<![\w/])(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)(\s?%|\s?k\b|\s?x\b)?", s, re.I):
        n = m.group(1).replace(",", "")
        if re.fullmatch(r"(19|20)\d{2}", n):
            continue  # years in dates
        out.append(n + (m.group(2) or "").strip().lower())
    return out


def _base(n: str) -> str:
    b = n.rstrip("%kx").strip()
    if n.endswith("k"):
        try:
            return str(int(float(b) * 1000))
        except ValueError:
            return b
    return b[:-2] if b.endswith(".0") else b


def years_in_record(rec: Record, today: date | None = None) -> float:
    today = today or date.today()
    spans = []

    def ym(s):
        m = re.match(r"(\d{1,2})/(\d{4})", s or "")
        if m:
            return int(m.group(2)) * 12 + int(m.group(1))
        if re.match(r"present|current|now", s or "", re.I):
            return today.year * 12 + today.month
        m = re.match(r"(\d{4})-(\d{2})", s or "")
        if m:
            return int(m.group(1)) * 12 + int(m.group(2))
        m = re.match(r"(\d{4})", s or "")
        return int(m.group(1)) * 12 + 1 if m else None
    for j in rec.jobs:
        a, b = ym(j.start), ym(j.end)
        if a and b and b >= a:
            spans.append((a, b))
    # overlapping jobs count once
    total, end = 0, None
    for a, b in sorted(spans):
        if end is None or a > end:
            total += b - a
            end = b
        elif b > end:
            total += b - end
            end = b
    return round(total / 12, 1)


def _years_allowed(rec: Record, facts: dict, today: date | None) -> tuple[float, dict]:
    ye = facts.get("years_experience") or {}
    total = ye.get("total") if isinstance(ye, dict) else ye
    try:
        have = float(re.search(r"\d+(?:\.\d+)?", str(total)).group(0)) if total not in (None, "") else years_in_record(rec, today)
    except AttributeError:
        have = years_in_record(rec, today)
    by = {}
    for k, v in ((ye.get("by_skill") or {}) if isinstance(ye, dict) else {}).items():
        m = re.search(r"\d+(?:\.\d+)?", str(v))
        if m:
            by[str(k).lower()] = float(m.group(0))
    return have, by


def is_conflict(target_company: str, industry: str, facts: dict) -> tuple[bool, str]:
    """facts.employer_conflicts entries: a name, or {employer|company_pattern|industry_pattern, rule, current_employer}."""
    for c in _list(facts.get("employer_conflicts")):
        if isinstance(c, dict):
            pats = [c.get("company_pattern"), c.get("industry_pattern")]
            name = c.get("employer") or c.get("name")
            if name and target_company and re.search(rf"\b{re.escape(str(name))}\b", target_company, re.I):
                return True, c.get("rule") or str(name)
            for p, field in zip(pats, (target_company, f"{industry} {target_company}")):
                if p and field:
                    try:
                        if re.search(p, field, re.I):
                            return True, c.get("rule") or p
                    except re.error:
                        continue
        elif c and target_company and re.search(rf"\b{re.escape(str(c))}\b", f"{target_company} {industry}", re.I):
            return True, str(c)
    return False, ""


def _current_employers(rec: Record, facts: dict) -> list[str]:
    out = [j.employer for j in rec.jobs if j.employer and re.match(r"present|current|now", j.end or "", re.I)]
    for c in _list(facts.get("employer_conflicts")):
        if isinstance(c, dict) and c.get("current_employer"):
            out.append(str(c["current_employer"]))
    return [re.sub(r"\s*\(.*?\)", "", e).strip() for e in out if e]


def check(text: str, rec: Record, facts: dict | None = None, posting: str = "", target_company: str = "",
          headline: str = "", cited: bool = False, today: date | None = None,
          extra_text: str = "", research: str = "", industry: str = "") -> list[Finding]:
    """extra_text: other things the person told us (answers.yaml) whose numbers may appear (start dates, contact).
    research: cited notes about the employer; its numbers and details may be quoted."""
    facts = facts or {}
    out: list[Finding] = []
    if not text or not text.strip():
        return out
    plain = re.sub(r"<(style|script)[^>]*>.*?</\1>", " ", text, flags=re.S | re.I)
    plain = re.sub(r"<[^>]+>", " ", plain).replace("&amp;", "&").replace("&nbsp;", " ")
    blob = record_blob(rec)
    facts_blob = " ".join(_vals(x) for k in ("titles_held", "schools", "credentials", "allowed_numbers") for x in _list(facts.get(k))).lower()

    for m in PLACEHOLDER.finditer(plain):
        out.append(Finding("placeholder", "error", m.group(0), "placeholder left in the document; fill it from the record or ask"))

    # numbers and metrics
    allowed = set()
    for a in _list(facts.get("allowed_numbers")):
        v = a.get("value") if isinstance(a, dict) else a
        allowed.update(_base(x) for x in numbers_in(str(v)))
    allowed.update(_base(x) for x in numbers_in(scrub(blob)))
    allowed.update(_base(x) for x in numbers_in(extra_text))
    allowed.update(_base(x) for x in numbers_in(scrub(research)))
    for v in rec.contact.values():
        allowed.update(_base(x) for x in numbers_in(str(v)))
    sc = scrub(plain)
    for m in re.finditer(r"(?<![\w/])(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)(\s?%|\s?k\b|\s?x\b)?", sc, re.I):
        raw = m.group(1).replace(",", "") + (m.group(2) or "").strip().lower()
        if re.fullmatch(r"(19|20)\d{2}", m.group(1)):
            continue
        after = sc[m.end(): m.end() + 30].lower()
        before = sc[max(0, m.start() - 25): m.start()].lower()
        if re.match(r"\s*\+?\s*(years?|yrs?)\b", after):
            continue  # years rule
        if re.search(r"(salary|pay|range|compensation|budget of)\W*\$?\s*$", before) or re.match(r"\s*(cad|usd|/hr|/hour|per hour|an hour|a year)\b", after):
            continue  # posted pay, not a claim
        if re.search(r"(page|step|day|week|tier|no\.|#)\s*$", before):
            continue
        b = _base(raw)
        if b in allowed or (len(b) >= 5 and b.isdigit() and not m.group(2) and not re.match(r"\s*[a-z]", after)):
            continue  # postal or id fragments
        out.append(Finding("number", "error", raw, "number not found in the record or allowed facts"))

    # years of experience
    have, by_skill = _years_allowed(rec, facts, today)
    for m in re.finditer(r"\b(\d{1,2}|" + "|".join(NUMBER_WORDS) + r")\s*\+?\s*(?:full\s+)?(?:years?|yrs?)\b(?!\s+ago)(.{0,40})", sc, re.I):
        raw = m.group(1).lower()
        n = int(raw) if raw.isdigit() else NUMBER_WORDS[raw]
        tail = m.group(2).lower()
        head = sc[max(0, m.start() - 20): m.start()].lower()
        if re.search(r"\b(first|within|per|every|in the (last|past))\s*$", head) or re.match(r"\s*(old|of age)\b", tail):
            continue
        limit = have
        for skill, yrs in by_skill.items():
            if skill in tail:
                limit = yrs
                break
        if n > limit + 0.5:
            out.append(Finding("years", "error", m.group(0)[:40].strip(), f"record supports about {limit:g} years"))

    # titles
    held = [t.lower() for t in list(rec.titles_held) + [str(x) for x in _list(facts.get("titles_held"))] if t]
    field_plain = (rec.field_plain or "").lower()
    if headline and held:
        lead = re.split(r"\s*[|·,]\s*", headline.strip())[0].strip().lower()
        lead = re.sub(r"\s*\(.*?\)", "", lead)
        if not any(h and (h == lead or h in lead or lead in h) for h in held) and not (field_plain and field_plain in headline.lower()):
            out.append(Finding("title", "error", headline, "headline does not lead with a title held or the field in plain words"))
    for m in re.finditer(r"\b(?:as an?|as the|my role as|worked as|I am an?|I'm an?|currently an?)\s+([A-Z][\w&/ -]{3,60}?)(?=[,.;:!?\n]| at | for | with | in |$)", plain):
        t = m.group(1).strip().lower()
        if held and not any(t == h or t.startswith(h[: max(6, len(h) // 2)]) or h.startswith(t) or h in t for h in held):
            out.append(Finding("title", "error", m.group(1).strip(), "title not held"))

    # schools and degrees
    schools = [str(e.get("school", "")).lower() for e in rec.education if e.get("school")]
    schools += [(_vals(s) if not isinstance(s, dict) else str(s.get("school") or "")).lower() for s in _list(facts.get("schools"))]
    schools = [re.sub(r"\s*\(.*?\)", "", s).strip() for s in schools if s]
    for m in re.finditer(r"\b((?:[A-Z][\w.&'-]+\s+){0,5}(?:University|College|Institute|Polytechnic|Academy)(?:\s+of(?:\s+[A-Z][\w.&'-]+){1,4})?)\b", plain):
        name = m.group(1).strip().lower()
        if name in ("university", "college", "institute", "polytechnic", "academy"):
            continue
        if not any(s and (s in name or name in s) for s in schools) and name not in blob:
            out.append(Finding("school", "error", m.group(1).strip(), "school not in the record"))
    cred_blob = blob + " " + facts_blob
    for m in re.finditer(r"\b(MBA|Ph\.?D|Master'?s(?: degree)?(?: of \w+| in \w+)?|M\.Sc|B\.Com|Bachelor of \w+(?: \w+)?|Associate'?s degree)\b", plain):
        d = m.group(1).lower()
        core = re.sub(r"'s|\.| degree", "", d)
        if core not in cred_blob.replace(".", "") and not (core.startswith("bachelor") and re.search(r"\bb\.?a\b|\bb\.?sc\b|\bbachelor", cred_blob) and core.split(" of ")[-1] in cred_blob):
            out.append(Finding("school", "error", m.group(1), "degree not in the record"))

    # credentials
    for m in re.finditer(r"\b(?:certified|licensed|registered|ticketed|accredited)\s+((?:[A-Z][\w+/-]*\s?){1,4})|\b((?:[A-Z][\w+/-]*\s){1,4})(?:certified|certification|certificate|licen[cs]e|ticket)\b", plain):
        name = (m.group(1) or m.group(2) or "").strip()
        if not name or len(name) < 3:
            continue
        toks = [t for t in tokens(name) if len(t) > 2]
        if toks and not all(t in cred_blob for t in toks):
            out.append(Finding("credential", "error", m.group(0).strip(), "certificate or licence not in the record or facts"))

    # names and phrases that must not appear
    for name in list(rec.never_mention) + [str(x) for x in _list(facts.get("never_mention"))]:
        n_ = re.sub(r"\s*\(.*?\)", "", str(name)).strip()
        if n_ and len(n_) > 2 and re.search(rf"\b{re.escape(n_)}\b", plain, re.I):
            out.append(Finding("never_mention", "error", n_, "a name you said must never appear"))
    for p in _list(facts.get("forbidden_claims")):
        p = str(p.get("phrase") if isinstance(p, dict) else p).strip()
        if not p:
            continue
        try:
            hit = re.search(p, plain, re.I)
        except re.error:
            hit = re.search(re.escape(p), plain, re.I)
        if hit:
            out.append(Finding("forbidden", "error", hit.group(0), "a claim you said is not true for you"))

    # employer conflicts
    conflict, why = is_conflict(target_company, industry, facts)
    if conflict:
        out.append(Finding("conflict", "error", target_company, f"this employer conflicts with your rule ({why}); do not apply or name it"))
        for e in _current_employers(rec, facts):
            if e and re.search(rf"\b{re.escape(e)}\b", plain, re.I):
                out.append(Finding("conflict", "error", e, "names your current employer to a conflicting employer"))

    # words copied from the posting that the record does not back
    if posting:
        post_toks = set(tokens(posting))
        rec_toks = set(tokens(blob)) | set(tokens(extra_text)) | set(tokens(facts_blob))
        rec_stems = {_stem(t) for t in rec_toks}
        for tok in sorted(set(tokens(text)) - rec_toks):
            if (_forms(tok) | {_stem(tok)}) & (rec_toks | rec_stems):
                continue  # specimens / specimen, labelled / labelling
            if tok in post_toks and not tok.isdigit() and len(tok) > 3 and tok not in COMMON and tok not in tokens(target_company):
                out.append(Finding("posting_only", "error", tok, "word comes from the posting, not the record; remove it or ask"))

    # stats without a source
    for m in re.finditer(r"\b\d+(?:\.\d+)?\s*[–-]\s*\d+(?:\.\d+)?\s*x\b[^.\n]{0,60}|\b(studies show|research shows|data shows|statistically|"
                         r"industry average|recruiters (?:say|report))\b", plain, re.I):
        line = next((l for l in plain.splitlines() if m.group(0) in l), "")
        if "http" not in line:
            out.append(Finding("unsourced", "error", m.group(0)[:80], "stat with no cited source on the same line"))

    # claims about the target employer
    if target_company:
        notes = (research or "").lower()
        for sent in re.split(r"(?<=[.!?])\s+|\n", plain):
            if not sent.strip():
                continue
            obs = OBSERVATION_RX.search(sent)
            about = re.search(re.escape(target_company), sent, re.I) or obs
            if not about:
                continue
            if re.search(r"\b(role|position|opening|posting|job|hiring|looking for)\b", sent, re.I) and not obs:
                continue  # naming the posting itself
            if obs and not notes:
                out.append(Finding("employer_claim", "error", sent.strip()[:100], "observation about the employer with no cited source"))
            elif obs and notes:
                specifics = [w for w in tokens(OBSERVATION_RX.sub(" ", sent)) if len(w) > 4 and w not in COMMON and w not in tokens(target_company)
                             and w not in STOP and w not in tokens(blob)]
                missing = [w for w in specifics if w not in notes][:3]
                if missing:
                    out.append(Finding("employer_claim", "error", sent.strip()[:100], f"details not in your research notes: {', '.join(missing)}"))
            elif not cited and CLAIM_VERBS.search(sent):
                out.append(Finding("employer_claim", "warn", sent.strip()[:100], "claim about the employer: cite a public source or cut it"))

    for m in FILLER.finditer(plain):
        out.append(Finding("filler", "warn", m.group(0), "filler word"))
    for w in _list(facts.get("warn_phrases")):
        if w and re.search(rf"\b{re.escape(str(w))}\b", plain, re.I):
            out.append(Finding("filler", "warn", str(w), "a word you asked to avoid"))

    seen, uniq = set(), []
    for f in out:
        k = (f.rule, f.match.lower())
        if k not in seen:
            seen.add(k)
            uniq.append(f)
    return uniq


def check_headline(headline: str, rec: Record, facts: dict | None = None) -> list[Finding]:
    return [f for f in check(headline or " ", rec, facts, headline=headline) if f.rule == "title"]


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


def summarize(findings: list[Finding]) -> dict:
    errs = [f for f in findings if f.severity == "error"]
    by_rule: dict[str, int] = {}
    for f in findings:
        by_rule[f.rule] = by_rule.get(f.rule, 0) + 1
    return {"ok": not errs, "errors": len(errs), "warnings": len(findings) - len(errs), "by_rule": by_rule}


def as_dicts(findings: list[Finding]) -> list[dict]:
    return [asdict(f) for f in findings]
