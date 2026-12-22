"""ATS gate for resumes (playbook 04). Stdlib only. Optional: pdftotext/pdfinfo (poppler) or pypdf for the PDF read-back.

Part 1, structure (0-100), ported from a proven verify-ats rule set:
  text 15, sections 20, contact 15, layout 20, images 10, fonts 10, charset 5, hidden 5.
  Critical (fails the gate whatever the score): too little text, two or more standard headings missing,
  no email in the body (or only in a <header>/<footer>), layout tables, text baked into images.
Part 2, PDF read-back: the PDF's own text must hold the name, email, phone, every section heading and every
  job (title, employer, start date) in order, fit the page limit, and not be garbled or merged.
Part 3, keyword coverage against the posting: report only, never part of the score. Each posting term is
  covered (on the resume), surface (in the record, so it can be added truthfully) or never_add (not in the
  record: do not add it).
"""
from __future__ import annotations

import argparse
import html
import json
import re
import shutil
import subprocess
import sys
import unicodedata
from pathlib import Path

WEIGHTS = {"text": 15, "sections": 20, "contact": 15, "layout": 20, "images": 10, "fonts": 10, "charset": 5, "hidden": 5}
TEXT_MIN_CHARS = 300
TEXT_LOW_WITH_IMG = 800
SAFE_FONTS = {"arial", "helvetica", "helvetica neue", "liberation sans", "dejavu sans", "calibri", "carlito", "cambria",
              "caladea", "candara", "corbel", "segoe ui", "tahoma", "verdana", "trebuchet ms", "times new roman", "times",
              "liberation serif", "tinos", "arimo", "georgia", "garamond", "book antiqua", "palatino", "palatino linotype",
              "lato", "roboto", "open sans", "noto sans", "noto serif", "source sans pro", "pt sans", "noto sans arabic",
              "noto sans cjk sc", "noto sans cjk jp", "noto sans jp", "noto sans kr", "noto sans sc"}
GENERIC = {"sans-serif", "serif", "monospace", "cursive", "fantasy", "system-ui", "ui-sans-serif", "ui-serif",
           "ui-monospace", "-apple-system", "blinkmacsystemfont", "inherit", "initial", "unset", "emoji", "math"}

# Headings are matched on the accent-folded, lowercased text; each term must start a word.
SECTIONS = {
    "experience": r"experience|work history|employment|career history|professional history|experien|parcours|trayectoria",
    "education": r"education|training|academic|formation|formacion|qualifications",
    "skills": r"skills|competen|proficienc|tools|equipment|habilidades|expertise",
    "summary": r"summary|profile|objective|about me|resume|perfil",
}
BONUS = r"certific|licen[cs]|tickets|projects|portfolio|languages|volunteer"
EMAIL = re.compile(r"[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}", re.I)
PHONE = re.compile(r"\+?\(?\d[\d\s().-]{6,23}\d")
MONTH_DATE = re.compile(r"\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\.? \d{4}\b")


def fold(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", s or "") if not unicodedata.combining(c)).lower()


def _strip_regions(src: str) -> str:
    src = re.sub(r"(?is)<(script|style|head)\b.*?</\1\s*>", " ", src)
    return re.sub(r"(?s)<!--.*?-->", " ", src)


def visible_text(src: str) -> str:
    body = re.sub(r"(?s)<[^>]+>", " ", _strip_regions(src))
    return " ".join(html.unescape(body).split())


def style_blobs(src: str) -> list[str]:
    blocks = re.findall(r"(?is)<style\b[^>]*>(.*?)</style>", src)
    inline = [a or b for a, b in re.findall(r"""(?is)\sstyle\s*=\s*(?:"([^"]*)"|'([^']*)')""", _strip_regions(src))]
    return [re.sub(r"(?s)/\*.*?\*/", " ", b) for b in blocks + inline]


def headings(src: str) -> list[str]:
    """Section headings. When the page uses <h2> for sections, job lines in <h3> are not counted as sections."""
    body = _strip_regions(src)
    found = re.findall(r"(?is)<h([1-6])\b[^>]*>(.*?)</h[1-6]\s*>", body)
    top = 2 if any(lvl == "2" for lvl, _ in found) else 6
    out = [visible_text(h) for lvl, h in found if int(lvl) <= top]
    out += [visible_text(h) for h in re.findall(r"""(?is)<[a-z0-9]+[^>]*class\s*=\s*["'][^"']*\bsection-title\b[^"']*["'][^>]*>(.*?)</""", body)]
    return [h for h in out if h]


def _has(rx: str, text: str) -> bool:
    return bool(re.search(r"(?<![a-z0-9])(?:" + rx + ")", text))


def has_phone(text: str) -> bool:
    return any(len(re.sub(r"\D", "", m)) >= 9 for m in PHONE.findall(text)[:50])


def link_contacts(src: str) -> tuple[bool, bool]:
    hrefs = [a or b for a, b in re.findall(r"""(?i)\bhref\s*=\s*(?:"([^"]*)"|'([^']*)')""", _strip_regions(src))]
    return (any(re.match(r"(?i)mailto:.+@.+", h.strip()) for h in hrefs), any(re.match(r"(?i)tel:.*\d", h.strip()) for h in hrefs))


def multi_column(blob: str) -> bool:
    m = re.search(r"(?i)column-count\s*:\s*(\d+)", blob)
    if m and int(m.group(1)) >= 2:
        return True
    for m in re.finditer(r"(?i)(?<![\w-])columns\s*:\s*([^;{}]+)", blob):
        if any(t.isdigit() and int(t) >= 2 for t in m.group(1).split()):
            return True
    return bool(re.search(r"(?i)grid-template-columns\s*:", blob))


def font_families(blobs: list[str]) -> set[str]:
    fams = set()
    for blob in blobs:
        for decl in re.findall(r"(?i)font-family\s*:\s*([^;{}]+)", blob):
            decl = re.sub(r"var\(\s*--[^,()]*,?", " ", decl)
            for f in decl.split(","):
                f = re.sub(r"[\"'()]", "", f).strip().lower()
                if f and f not in GENERIC:
                    fams.add(f)
    return fams


def grade(score: int) -> str:
    return "A" if score >= 90 else "B" if score >= 80 else "C" if score >= 70 else "D" if score >= 60 else "F"


def check_structure(src: str, template: bool = False) -> dict:
    """Score one resume HTML. template=True accepts {{email}} / {{phone}} placeholders and skips the date check."""
    checks: list[dict] = []

    def add(cid: str, sev: str, msg: str):
        checks.append({"id": cid, "severity": sev, "message": msg})

    score = 0
    text = visible_text(src)
    blobs = style_blobs(src)
    imgs = [t for t in re.findall(r"(?is)<img\b[^>]*>", _strip_regions(src))]

    if len(text) >= TEXT_MIN_CHARS:
        score += WEIGHTS["text"]
    else:
        add("text-layer", "critical", f"too little text ({len(text)} chars); likely image-only")

    heads = " | ".join(fold(h) for h in headings(src))
    found = {k for k, rx in SECTIONS.items() if _has(rx, heads)}
    missing = [k for k in ("experience", "education", "skills") if k not in found]
    score += 5 * (3 - len(missing))
    score += 5 if "summary" in found else min(5, 2 * len(re.findall(r"(?<![a-z0-9])(?:" + BONUS + ")", heads)))
    if missing:
        add("section-headings", "critical" if len(missing) >= 2 else "warning",
            "missing standard heading(s): " + ", ".join(missing) + " (use Experience, Education, Skills)")

    body_only = re.sub(r"(?is)<(header|footer)\b.*?</\1\s*>", " ", src)
    body_text = visible_text(body_only)
    l_email, l_phone = link_contacts(src)
    b_email, _ = link_contacts(body_only)
    has_email = bool(EMAIL.search(text)) or l_email or (template and "{{email}}" in text)
    email_body = bool(EMAIL.search(body_text)) or b_email or (template and "{{email}}" in body_text)
    phone = has_phone(text) or l_phone or (template and "{{phone}}" in text)
    if email_body:
        score += 10
    elif has_email:
        add("email-in-header-footer", "critical", "email only inside <header>/<footer>; many ATS drop those: move it into the body")
    else:
        add("email-missing", "critical", "no email in the body")
    if phone:
        score += 5
    else:
        add("phone-missing", "info", "no phone number found (many intake forms expect one)")

    layout = WEIGHTS["layout"]
    n_tables = len(re.findall(r"(?i)<table\b", _strip_regions(src)))
    if n_tables:
        layout -= 12
        add("layout-tables", "critical", f"{n_tables} <table> element(s): tables scramble reading order; use one column")
    if any(multi_column(b) for b in blobs):
        layout -= 8
        add("multi-column", "warning", "multi-column CSS (columns or grid): one column parses most reliably")
    if any(re.search(r"(?i)position\s*:\s*(absolute|fixed)", b) for b in blobs):
        layout -= 4
        add("absolute-positioning", "warning", "absolute or fixed positioning (text boxes) can break reading order")
    if any(re.search(r"(?i)float\s*:\s*(left|right)|display\s*:\s*(inline-)?(flex|grid)", b) for b in blobs):
        layout -= 4
        add("side-by-side", "warning", "float, flex or grid puts text side by side; some parsers merge the lines")
    score += max(0, layout)

    if imgs and len(text) < TEXT_LOW_WITH_IMG:
        add("images-text-baked", "critical", f"{len(imgs)} image(s) and little text: words inside images are invisible to ATS")
    elif imgs or re.search(r"(?i)<(svg|canvas)\b", _strip_regions(src)) or any("background-image" in b.lower() for b in blobs):
        score += WEIGHTS["images"] - 5
        add("images", "warning", "image or graphic present: keep every word as real text")
    else:
        score += WEIGHTS["images"]

    bad_fonts = sorted(f for f in font_families(blobs) if f not in SAFE_FONTS)
    if bad_fonts:
        score += max(0, WEIGHTS["fonts"] - 3 * len(bad_fonts))
        add("fonts", "warning", "non-standard fonts: " + ", ".join(bad_fonts) + " (use Arial, Calibri, Georgia, Times New Roman)")
    else:
        score += WEIGHTS["fonts"]

    if re.search(r"""(?i)<meta[^>]+charset\s*=\s*["']?\s*utf-8""", src):
        score += WEIGHTS["charset"]
    else:
        add("charset", "warning", 'declare <meta charset="utf-8">')

    hidden = []
    if any(re.search(r"(?i)display\s*:\s*none", b) for b in blobs):
        hidden.append("display:none")
    if any(re.search(r"(?i)visibility\s*:\s*hidden", b) for b in blobs):
        hidden.append("visibility:hidden")
    for b in blobs:
        for m in re.finditer(r"(?i)font-size\s*:\s*(\d+(?:\.\d+)?)\s*(px|pt)?", b):
            if float(m.group(1)) < 6:
                hidden.append("tiny text")
                break
    inline = [a or b2 for a, b2 in re.findall(r"""(?is)\sstyle\s*=\s*(?:"([^"]*)"|'([^']*)')""", _strip_regions(src))]
    if any(re.search(r"(?i)(?:^|;)\s*(?:-webkit-text-fill-)?color\s*:\s*(?:#fff(?:fff)?\b|white\b|rgb\(\s*255\s*,\s*255\s*,\s*255\s*\))", s) for s in inline):
        hidden.append("white text")
    if hidden:
        add("hidden-text", "warning", "possible hidden text: " + ", ".join(sorted(set(hidden))))
    else:
        score += WEIGHTS["hidden"]

    if not template and not MONTH_DATE.search(text):
        add("dates", "info", "no dates in Mon YYYY form found")
    if not template:
        long_words = [w for w in re.findall(r"\S{32,}", text) if not re.search(r"https?:|www\.|@|/", w)]
        if long_words:
            add("merged-words", "warning", "very long word(s), probably merged: " + ", ".join(long_words[:3]))

    score = max(0, min(100, round(score)))
    critical = [c["message"] for c in checks if c["severity"] == "critical"]
    issues = [c["message"] for c in checks if c["severity"] != "critical"]
    return {"score": score, "grade": grade(score), "critical": critical, "issues": issues, "checks": checks}


# ---------------------------------------------------------------- keywords

# Short form -> spelled-out form. Used to match a posting term in either form and to spell skills out on the
# resume as "Long Form (SHORT)". Only true equivalents: never an umbrella term.
SHORT_FORMS = {
    "WMS": "Warehouse Management System", "MHE": "Material Handling Equipment", "PPE": "Personal Protective Equipment",
    "LOTO": "Lockout/Tagout", "WHMIS": "Workplace Hazardous Materials Information System",
    "HACCP": "Hazard Analysis and Critical Control Points", "EHR": "Electronic Health Records",
    "EMR": "Electronic Medical Records", "ECG": "Electrocardiogram", "EKG": "Electrocardiogram",
    "CPR": "Cardiopulmonary Resuscitation", "BLS": "Basic Life Support", "ACLS": "Advanced Cardiovascular Life Support",
    "PALS": "Pediatric Advanced Life Support", "AED": "Automated External Defibrillator",
    "LIS": "Laboratory Information System", "POCT": "Point-of-Care Testing", "POS": "Point of Sale",
    "CRM": "Customer Relationship Management", "ERP": "Enterprise Resource Planning",
    "HRIS": "Human Resources Information System", "HVAC": "Heating, Ventilation and Air Conditioning",
    "PLC": "Programmable Logic Controller", "CNC": "Computer Numerical Control", "CAD": "Computer-Aided Design",
    "SEO": "Search Engine Optimization", "SEM": "Search Engine Marketing", "PPC": "Pay-Per-Click",
    "KPI": "Key Performance Indicators", "SOP": "Standard Operating Procedures", "GMP": "Good Manufacturing Practice",
    "GLP": "Good Laboratory Practice", "QA": "Quality Assurance", "QC": "Quality Control", "FIFO": "First In, First Out",
    "ECE": "Early Childhood Education", "IEP": "Individualized Education Program", "AP": "Accounts Payable",
    "AR": "Accounts Receivable", "RevOps": "Revenue Operations", "GTM": "Go-to-Market", "ABM": "Account-Based Marketing",
    "GA4": "Google Analytics 4", "MS Office": "Microsoft Office", "AWS": "Amazon Web Services", "GCP": "Google Cloud Platform",
    "CDL": "Commercial Driver's License", "RF": "Radio Frequency", "ADL": "Activities of Daily Living",
    "PSW": "Personal Support Worker", "CNA": "Certified Nursing Assistant", "MOA": "Medical Office Assistant",
}
LONG_TO_SHORT = {}
for _s, _l in SHORT_FORMS.items():
    LONG_TO_SHORT.setdefault(_l.lower(), _s)

# Common posting terms across fields. Used only to SPOT terms in a posting; a term is suggested for the resume
# only when the record already has it.
TERMS = [
    # office and admin
    "Microsoft Office", "Excel", "Word", "Outlook", "PowerPoint", "Google Workspace", "Google Sheets", "SharePoint",
    "data entry", "scheduling", "calendar management", "bookkeeping", "QuickBooks", "Sage", "Xero", "payroll",
    "accounts payable", "accounts receivable", "invoicing", "reception", "customer service", "filing", "minute taking",
    "CRM", "Salesforce", "HubSpot", "ERP", "SAP", "Workday", "HRIS", "ADP", "records management",
    # healthcare and care
    "phlebotomy", "venipuncture", "specimen processing", "specimen accessioning", "specimen collection", "ECG", "EKG",
    "EMR", "EHR", "Epic", "Cerner", "Meditech", "CPR", "BLS", "ACLS", "PALS", "first aid", "infection control",
    "HIPAA", "PHIPA", "vital signs", "medication administration", "patient care", "personal care", "dementia care",
    "palliative care", "charting", "sterilization", "LIS", "point-of-care testing", "ADL", "mobility assistance",
    # trades
    "HVAC", "electrical", "plumbing", "welding", "MIG", "TIG", "blueprint reading", "CNC", "PLC", "AutoCAD",
    "lockout/tagout", "LOTO", "fall protection", "confined space", "WHMIS", "OSHA", "scaffolding", "Red Seal",
    "journeyman", "apprentice", "power tools", "hand tools", "troubleshooting", "preventive maintenance", "carpentry",
    "framing", "drywall", "concrete",
    # warehouse and driving
    "forklift", "reach truck", "counterbalance", "order picker", "pallet jack", "RF scanner", "WMS",
    "shipping and receiving", "inventory", "cycle count", "picking", "packing", "loading", "FIFO", "MHE", "PPE",
    "CDL", "clean abstract", "dispatch", "route planning", "night shift",
    # retail and hospitality
    "cash handling", "POS", "point of sale", "merchandising", "visual merchandising", "loss prevention", "FOODSAFE",
    "food handler", "food safety", "HACCP", "Serving It Right", "Smart Serve", "barista", "food preparation",
    "line cook", "upselling", "opening and closing",
    # education and child care
    "classroom management", "lesson planning", "IEP", "early childhood education", "ECE", "child care",
    "special needs", "behaviour support", "criminal record check", "vulnerable sector check", "DBS",
    # public sector
    "policy analysis", "briefing notes", "stakeholder engagement", "procurement", "security clearance", "bilingual",
    "French", "Spanish",
    # tech and data
    "Python", "JavaScript", "TypeScript", "SQL", "Java", "C#", "React", "Node.js", "AWS", "Azure", "GCP", "Docker",
    "Kubernetes", "Git", "Linux", "REST API", "CI/CD", "Tableau", "Power BI", "Looker Studio", "Looker",
    # marketing
    "SEO", "SEM", "PPC", "Google Analytics", "GA4", "Google Ads", "Meta Ads", "email marketing", "Mailchimp", "Marketo",
    "lead scoring", "lead routing", "marketing automation", "content marketing", "social media", "copywriting",
    "Canva", "Photoshop", "Figma", "Zapier", "Adobe",
    # general
    "project management", "budgeting", "training", "team leadership", "supervision", "coaching", "reporting",
    "driver's licence", "driver's license", "quality control", "quality assurance",
]
ACRONYM_SKIP = {"US", "USA", "UK", "EU", "EEO", "EOE", "AA", "OR", "AND", "THE", "WE", "OUR", "YOU", "AM", "PM", "ID",
                "FAQ", "TBD", "ETC", "FT", "PT", "LLC", "INC", "LTD", "CEO", "CFO", "COO", "CTO", "DEI", "EST", "PST",
                "CST", "MST", "ET", "BC", "ON", "AB", "QC", "NY", "WA", "CO", "TX", "CA", "CAD", "USD", "GBP", "AUD",
                "NZ", "AU", "JD", "ASAP", "NOTE", "NB", "NS", "MB", "SK", "PEI", "NL", "YT", "NT", "NU", "HQ", "OK",
                "IN", "IS", "IT", "AT", "TO", "OF", "BY", "AS", "IF", "NO", "SO", "UP", "ALL", "NEW", "NOT", "VS",
                "HR", "DOE", "FTE", "PTO", "RRSP", "401K", "K", "AI"}
REQ_HINT = re.compile(r"(require|must|qualif|experience (with|in)|proficien|you have|you bring|you.ll need|need to|"
                      r"skills|years of|knowledge of|familiar|certif|licen[cs]e|ticket|ability to|asset|nice to have|preferred)", re.I)


def _forms(term: str) -> list[str]:
    t = " ".join(term.split())
    forms = {t}
    key = t.lower()
    for s, l in SHORT_FORMS.items():
        if key == s.lower() or key == l.lower():
            forms |= {s, l}
    for f in list(forms):
        if len(f) > 3 and not f.endswith("s"):
            forms.add(f + "s")
        elif len(f) > 4 and f.endswith("s") and not f.endswith("ss") and f[-2:] != "us" and not f.isupper():
            forms.add(f[:-1])  # "specimens" in a posting is "specimen" in a record
    return sorted(forms, key=len, reverse=True)


def term_re(t: str) -> re.Pattern:
    """Short all-caps terms (AI, SEO, POS) match case-sensitively so ordinary words do not count."""
    flags = 0 if (t.replace("/", "").isupper() and len(t) <= 5) else re.I
    return re.compile(r"(?<![A-Za-z0-9])" + re.escape(t).replace(r"\ ", r"\s+") + r"(?![A-Za-z0-9])", flags)


def has_term(term: str, text: str) -> bool:
    return any(term_re(f).search(text or "") for f in _forms(term))


def posting_terms(posting: str, extra_terms: list[str] | None = None) -> tuple[list[str], list[str]]:
    """Terms the posting names (from TERMS, short forms, extra terms and its own acronyms) and the subset in requirement lines."""
    req_blob = " ".join(ln for ln in re.split(r"[\n\r]+|(?<=[.;])\s+", posting or "") if REQ_HINT.search(ln))
    # Longest terms first; each match is blanked so "Looker" is not counted again inside "Looker Studio".
    work = " ".join((posting or "").split())
    cands = {str(t).strip().lower(): str(t).strip() for t in list(TERMS) + list(extra_terms or []) if str(t).strip()}
    found: list[tuple[int, str]] = []
    canon_seen = set()

    def take(t: str) -> None:
        nonlocal work
        spans = [m.span() for f in _forms(t) for m in term_re(f).finditer(work)]
        if not spans:
            return
        canon = LONG_TO_SHORT.get(SHORT_FORMS.get(t, t).lower(), SHORT_FORMS.get(t, t).lower()).lower()
        first = min(spans)
        shown = work[first[0]:first[1]]  # the posting's own wording
        shown = shown if (shown.isupper() or shown[:1].isupper() or t == t.lower()) else t
        for a, b in spans:
            work = work[:a] + " " * (b - a) + work[b:]
        if canon in canon_seen:
            return
        canon_seen.add(canon)
        found.append((first[0], shown))

    for t in sorted(cands.values(), key=len, reverse=True):
        take(t)
    for a in sorted(set(re.findall(r"(?<![A-Za-z0-9])([A-Z][A-Z0-9/&+]{1,6})(?![A-Za-z0-9])", work))):
        if a not in ACRONYM_SKIP and not a.isdigit() and a.lower() not in cands:
            take(a)
    terms = [t for _, t in sorted(found)]
    must = [t for t in terms if has_term(t, req_blob)]
    return terms, must


def keyword_report(posting: str, resume_text: str, record_text: str = "", extra_terms: list[str] | None = None) -> dict:
    """covered: on the resume. surface: in the record, so it can be added truthfully. never_add: not in the record."""
    terms, must = posting_terms(posting, extra_terms)
    covered, surface, never = [], [], []
    for t in terms:
        if has_term(t, resume_text):
            covered.append(t)
        elif record_text and has_term(t, record_text):
            surface.append(t)
        else:
            never.append(t)
    pct = round(100 * len(covered) / len(terms)) if terms else None
    return {"terms": terms, "must_haves": must, "covered": covered, "surface": surface, "never_add": never,
            "missing": surface + never, "missing_must_haves": [t for t in must if t not in covered],
            "percent": pct, "coverage": pct,
            "note": "Add a 'surface' term only by rephrasing a true line from the record. Never add a 'never_add' term."}


def coverage(text: str, keywords: list[str]) -> dict:
    """Plain coverage of a given keyword list (both short and long forms count)."""
    covered = [k for k in keywords if has_term(k, text)]
    missing = [k for k in keywords if k not in covered]
    pct = round(100 * len(covered) / len(keywords)) if keywords else None
    return {"covered": covered, "missing": missing, "percent": pct, "coverage": pct,
            "note": "Close a gap only by rephrasing a true fact from the record; never add a keyword the record cannot back."}


# ---------------------------------------------------------------- PDF read-back

def extract_pdf_text(pdf: Path) -> tuple[str | None, str]:
    """Return (text, tool). text is None when no reader is installed; tool then holds the install hint."""
    if shutil.which("pdftotext"):
        r = subprocess.run(["pdftotext", "-enc", "UTF-8", str(pdf), "-"], capture_output=True, text=True)
        if r.returncode == 0:
            return r.stdout, "pdftotext"
    try:
        import pypdf  # type: ignore
        reader = pypdf.PdfReader(str(pdf))
        return "\n".join((p.extract_text() or "") for p in reader.pages), "pypdf"
    except ImportError:
        pass
    except Exception as ex:  # a broken PDF is a failed read-back, not a missing tool
        return "", f"pypdf error: {ex}"
    return None, ("no PDF text reader: install poppler (macOS: brew install poppler; Linux: apt install poppler-utils) "
                  "or run: callback repair. Until then open the PDF, select all, copy, and check the text by hand")


def pdf_text(pdf: Path) -> str | None:
    return extract_pdf_text(pdf)[0]


def pdf_pages(pdf: Path) -> int | None:
    if shutil.which("pdfinfo"):
        out = subprocess.run(["pdfinfo", str(pdf)], capture_output=True, text=True).stdout
        m = re.search(r"^Pages:\s+(\d+)", out, re.M)
        if m:
            return int(m.group(1))
    try:
        import pypdf  # type: ignore
        return len(pypdf.PdfReader(str(pdf)).pages)
    except Exception:
        pass
    try:
        n = len(re.findall(rb"/Type\s*/Page(?!s)", Path(pdf).read_bytes()))
        return n or None
    except OSError:
        return None


def garbled(text: str) -> bool:
    if not text.strip():
        return True
    bad = sum(1 for ch in text if ch == "�" or "" <= ch <= "" or (ord(ch) < 32 and ch not in "\n\r\t\f"))
    return bad / max(1, len(text)) > 0.01


def _norm(s: str) -> str:
    s = (s or "").replace("–", "-").replace("—", "-").replace(" ", " ")
    for lig, rep in {"ﬀ": "ff", "ﬁ": "fi", "ﬂ": "fl", "ﬃ": "ffi", "ﬄ": "ffl"}.items():
        s = s.replace(lig, rep)
    return " ".join(s.split()).lower()


def readback(text: str, expect: list[str] | None = None, jobs: list[dict] | None = None,
             section_heads: list[str] | None = None, pages: int | None = None, max_pages: int = 1) -> dict:
    """Check PDF text. expect: items that must appear in this order (name, email...). Phones compare by digits.
    jobs: [{title, employer, start}] each must appear, in order, title/start within 300 chars of the employer."""
    problems, warnings = [], []
    flat = _norm(text)
    digits = re.sub(r"\D", "", text)
    if len(flat) < TEXT_MIN_CHARS:
        problems.append(f"no usable text layer ({len(flat)} chars)")
    pos = 0
    for item in expect or []:
        it = _norm(item)
        if not it:
            continue
        d = re.sub(r"\D", "", item)
        if len(d) >= 7 and len(d) >= len(re.sub(r"[\d\s()+.-]", "", item)):  # a phone number
            if d not in digits:
                problems.append(f"missing: {item}")
            continue
        i = flat.find(it, pos)
        if i >= 0:
            pos = i + len(it)
        elif it in flat:
            problems.append(f"out of order: {item}")
        else:
            problems.append(f"missing: {item}")
    last = -1
    for h in section_heads or []:
        i = flat.find(_norm(h), last + 1)  # the word may also stand in the text above, as in "tools and skills: ..."
        if i < 0:
            problems.append(f"heading {'out of order' if _norm(h) in flat else 'missing'}: {h}")
        else:
            last = i
    cur = 0
    for j in jobs or []:
        emp = _norm(j.get("employer", ""))
        if not emp:
            continue
        i = flat.find(emp, cur)
        if i < 0:
            problems.append(("employer out of order: " if emp in flat else "employer missing: ") + j.get("employer", ""))
            continue
        window = flat[max(0, i - 300): i + len(emp) + 300]
        for key in ("title", "start"):
            v = _norm(j.get(key, ""))
            if v and v not in window:
                problems.append(f"{key} not next to {j.get('employer')}: {j.get(key)}")
        cur = i + len(emp)
    if garbled(text):
        problems.append("garbled text (unreadable glyphs)")
    if any(ch in text for ch in "ﬀﬁﬂﬃﬄ"):
        warnings.append("ligature glyphs (fi, fl) can split words in some ATS")
    merged = [w for w in re.findall(r"\S{32,}", text) if not re.search(r"https?:|www\.|@|/", w)]
    if merged:
        problems.append("merged words: " + ", ".join(merged[:3]))
    if pages is not None and pages > max_pages:
        problems.append(f"{pages} pages (limit {max_pages})")
    return {"ok": not problems, "problems": problems, "warnings": warnings, "pages": pages, "max_pages": max_pages,
            "chars": len(flat), "missing": [p.split(": ", 1)[1] for p in problems if p.startswith("missing: ")],
            "in_order": not any("out of order" in p for p in problems), "garbled": garbled(text)}


def gate(html_path: Path | None = None, pdf_path: Path | None = None, expect: list[str] | None = None,
         keywords: list[str] | None = None, min_score: int = 85, max_pages: int = 1, template: bool = False,
         posting: str = "", record_text: str = "", extra_terms: list[str] | None = None,
         jobs: list[dict] | None = None, section_heads: list[str] | None = None) -> dict:
    """pass = structure >= min_score with no critical issue, and the PDF read-back passes when a PDF exists
    and a reader is installed. Keyword coverage never changes pass."""
    res: dict = {"pass": True, "min_score": min_score}
    text = ""
    if html_path:
        src = Path(html_path).read_text(encoding="utf-8")
        res["structure"] = check_structure(src, template)
        if res["structure"]["score"] < min_score or res["structure"]["critical"]:
            res["pass"] = False
        text = visible_text(src)
    if pdf_path and Path(pdf_path).is_file():
        pt, tool = extract_pdf_text(Path(pdf_path))
        pages = pdf_pages(Path(pdf_path))
        if pt is None:
            p = {"ok": None, "note": tool, "pages": pages, "max_pages": max_pages}
            if pages is not None and pages > max_pages:
                p["ok"] = False
                p["problems"] = [f"{pages} pages (limit {max_pages})"]
        else:
            p = readback(pt, expect, jobs, section_heads, pages, max_pages)
            p["tool"] = tool
            text = pt
        res["parse"] = p
        if p.get("ok") is False:
            res["pass"] = False
    if posting:
        res["keywords"] = keyword_report(posting, text, record_text, extra_terms)
    elif keywords:
        res["keywords"] = coverage(text, keywords)
    return res


PLAIN = {
    "text-layer": "Make sure the resume is real text, not a picture or a scan.",
    "section-headings": "Use the plain headings Experience, Education and Skills.",
    "email-missing": "Put your email address in the top lines of the page.",
    "email-in-header-footer": "Move your email out of the page header into the first lines of the page.",
    "phone-missing": "Add a phone number to the top lines if you have one.",
    "layout-tables": "Rebuild without tables; Callback's templates are one column.",
    "multi-column": "Use a one-column template.",
    "side-by-side": "Use a template that does not put text side by side.",
    "absolute-positioning": "Remove text boxes.",
    "images-text-baked": "Type the words out instead of using an image.",
    "images": "Remove images and logos.",
    "fonts": "Switch to a standard font (Arial, Calibri, Georgia).",
    "charset": "Rebuild with a Callback template.",
    "hidden-text": "Remove hidden or white text; recruiters see it.",
    "merged-words": "Check those words have spaces; rebuild the PDF.",
}


def report(res: dict, guidance: str = "some_help") -> str:
    """Plain report. guidance_level: step_by_step adds what to do for each issue; just_do_it keeps only problems."""
    lines = []
    terse = guidance == "just_do_it"
    s = res.get("structure")
    if s:
        lines.append(f"Structure: {s['score']}/100 ({s.get('grade', grade(s['score']))}). Critical issues: {', '.join(s['critical']) or 'none'}")
        for c in s.get("checks", []):
            if c["severity"] == "critical":
                continue
            if terse and c["severity"] == "info":
                continue
            lines.append(f"  - {c['message']}")
            if guidance == "step_by_step" and c["id"] in PLAIN:
                lines.append(f"    What to do: {PLAIN[c['id']]}")
        if guidance == "step_by_step":
            for c in s.get("checks", []):
                if c["severity"] == "critical" and c["id"] in PLAIN:
                    lines.append(f"  - Fix first: {PLAIN[c['id']]}")
    p = res.get("parse")
    if p:
        if p.get("ok") is None:
            lines.append(f"PDF read-back: skipped ({p.get('note')})")
        else:
            lines.append(f"PDF read-back: {'pass' if p['ok'] else 'FAIL'} ({p.get('pages')} page(s), limit {p.get('max_pages')}; "
                         f"read with {p.get('tool', 'n/a')})")
            lines += [f"  - {x}" for x in p.get("problems", [])]
            if not terse:
                lines += [f"  - note: {x}" for x in p.get("warnings", [])]
    k = res.get("keywords")
    if k:
        if "terms" in k:
            lines.append(f"Keywords: {k['percent'] if k['percent'] is not None else 'n/a'}% of {len(k['terms'])} posting terms on the resume.")
            if k["surface"]:
                lines.append(f"  - In your record, can be added truthfully: {', '.join(k['surface'])}")
            if k["never_add"]:
                lines.append(f"  - Not in your record, never add: {', '.join(k['never_add'])}")
            if k["missing_must_haves"] and not terse:
                lines.append(f"  - Must-haves not on the resume: {', '.join(k['missing_must_haves'])}")
            if guidance == "step_by_step" and k["never_add"]:
                lines.append("    What to do: if you really have one of the 'never add' items, tell me and I will add it to your record first.")
        else:
            lines.append(f"Keywords: {k['percent']}% covered. Missing, not added: {', '.join(k['missing']) or 'none'}")
    lines.append("ATS gate: PASS" if res["pass"] else "ATS gate: FAIL")
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("file", nargs="?", help="resume .html or .pdf")
    ap.add_argument("--template", action="store_true", help="the file is a template with {{placeholders}}")
    ap.add_argument("--min", type=int, default=85)
    ap.add_argument("--pdf", default="")
    ap.add_argument("--keywords", default="", help="comma list to check coverage of")
    ap.add_argument("--posting", default="", help="posting text file: report covered / surface / never_add terms")
    ap.add_argument("--record", default="", help="record.md, to split missing terms into surface and never_add")
    ap.add_argument("--expect", default="", help="comma list that must appear in the PDF text, in order")
    ap.add_argument("--max-pages", type=int, default=1)
    ap.add_argument("--guidance", default="some_help", choices=["step_by_step", "some_help", "just_do_it"])
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--templates", action="store_true", help="render every resume template with the demo personas and score them")
    a = ap.parse_args(argv)
    if a.templates:
        from .build import check_templates
        rows = check_templates()
        ok = all(r["pass"] for r in rows)
        print(json.dumps(rows, indent=2) if a.json else "\n".join(
            f"{r['template']:<22} {r['persona']:<12} {r['score']}/100 {'PASS' if r['pass'] else 'FAIL'} {'; '.join(r['problems'])}" for r in rows))
        return 0 if ok else 1
    if not a.file:
        ap.error("give a file, or --templates")
    f = Path(a.file)
    html_p = f if f.suffix.lower() in (".html", ".htm") else None
    pdf_p = Path(a.pdf) if a.pdf else (f if f.suffix.lower() == ".pdf" else None)
    posting = Path(a.posting).read_text(encoding="utf-8") if a.posting else ""
    record = Path(a.record).read_text(encoding="utf-8") if a.record else ""
    res = gate(html_p, pdf_p, [x.strip() for x in a.expect.split(",") if x.strip()],
               [k.strip() for k in a.keywords.split(",") if k.strip()], a.min, a.max_pages, a.template,
               posting=posting, record_text=record)
    print(json.dumps(res, indent=2) if a.json else report(res, a.guidance))
    return 0 if res["pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
