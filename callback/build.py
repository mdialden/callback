"""Build a tailored resume, cover letter and proof-of-work page from the record only, then PDF them.

tailor(prof, job, out_dir) writes:
  posting.txt, resume.html, resume.pdf, cover.md, cover.txt, cover.html, cover.pdf, claims.md, ats.txt, pack.json
  and First-Last-Resume-Company.pdf / First-Last-Cover-Company.pdf copies for upload.
It returns a result dict with "ready" True only when the claims check has no errors and the ATS gate passes.
Nothing is taken from the posting except the order of lines (most relevant first), which held title leads the
headline, and the coverage report.

Templates: templates/resume/{classic,modern,compact}.html, templates/cover-letter.html, templates/proof-of-work.html.
A person can drop their own copy at me/templates/resume/<style>.html; it must still pass the ATS gate.
Mustache-style tags: {{name}} (escaped), {{{raw}}}, {{#list}}..{{/list}}, {{^empty}}..{{/empty}}, {{.}}.

PDF: weasyprint if installed, else headless Chrome, Chromium or Edge, else the person prints the HTML to PDF.
One page: when the PDF runs over, it tightens step by step (spacing, font, older bullets, short skill forms...)
and logs each step. It never drops a licence or certification.
"""
from __future__ import annotations

import copy
import html
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import date
from pathlib import Path

from . import ats, claims, paths
from .profile import MONTHS, Profile, mon_yyyy

STYLES = ("classic", "modern", "compact")
MODERN_PACKS = {"software", "marketing-ops", "creative", "admin"}
HEADLINE_MAX = 64
FONT_OF = {"classic": 'Georgia, "Times New Roman", serif', "modern": "Arial, Helvetica, sans-serif",
           "compact": "Calibri, Carlito, Arial, sans-serif"}

CHROME_CANDIDATES = [
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
    "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
]
NO_PDF = ("No PDF maker found (weasyprint, Chrome, Chromium or Edge). Open the .html file in a browser and print it "
          "to PDF: paper Letter (US, Canada) or A4, margins default, headers and footers off. "
          "Or run: callback repair, or install Google Chrome.")


# ---------------------------------------------------------------- PDF

def find_chrome() -> str | None:
    env = os.environ.get("CALLBACK_CHROME")
    if env and Path(env).exists():
        return env
    for name in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "chrome", "msedge"):
        p = shutil.which(name)
        if p:
            return p
    home = [str(Path.home() / c.lstrip("/")) for c in CHROME_CANDIDATES if c.startswith("/")]
    if os.environ.get("LOCALAPPDATA"):
        home.append(os.path.join(os.environ["LOCALAPPDATA"], "Google", "Chrome", "Application", "chrome.exe"))
    for p in CHROME_CANDIDATES + home:
        if Path(p).exists():
            return p
    return own_chromium()


def own_chromium() -> str | None:
    """The private Chromium the installer adds when the computer has no Chrome or Edge."""
    base = Path(os.environ.get("PLAYWRIGHT_BROWSERS_PATH") or paths.ENGINE / "browsers")
    for pat in ("chromium-*/chrome-mac*/*.app/Contents/MacOS/*", "chromium-*/chrome-linux*/chrome", "chromium-*/chrome-win*/chrome.exe"):
        hits = sorted(base.glob(pat))
        if hits:
            return str(hits[-1])
    return None


# A small helper that holds a headless browser: it closes the browser when its input ends, which happens however the program that
# started it stops, also when that one is killed. It is the browser's parent, so it can never stop another program by mistake.
KEEPER = """
import os, signal, subprocess, sys, threading
p = subprocess.Popen(sys.argv[1:], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, start_new_session=True)
def end():
    sys.stdin.buffer.read()
    p.terminate()
    try:
        p.wait(5)
    except subprocess.TimeoutExpired:
        p.kill()
threading.Thread(target=end, daemon=True).start()
code = p.wait()
if os.name != "nt":
    try:
        os.killpg(p.pid, signal.SIGKILL)  # a part of the browser can stay behind, busy, after the browser itself has ended
    except OSError:
        pass
sys.exit(code)
"""


class Tied(subprocess.Popen):
    """A headless browser that ends with this program. Nobody can see its forms, so there is nothing to keep open."""

    def __init__(self, args, stderr=subprocess.DEVNULL):
        own = {"creationflags": 0x00000208} if os.name == "nt" else {"start_new_session": True}  # Ctrl+C reaches us, not the helper
        super().__init__([sys.executable, "-I", "-c", KEEPER, *args], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=stderr, **own)

    def terminate(self) -> None:
        try:
            self.stdin.close()
        except OSError:
            pass
        try:
            self.wait(30)
        except subprocess.TimeoutExpired:
            pass

    kill = terminate


def has_weasyprint() -> bool:
    try:
        import weasyprint  # type: ignore  # noqa: F401
        return True
    except Exception:  # ImportError, or OSError when its system libraries are missing
        return False


def pdf_engine() -> str | None:
    """CALLBACK_PDF_ENGINE=chrome|weasyprint forces one. Default: weasyprint, then Chrome."""
    want = os.environ.get("CALLBACK_PDF_ENGINE", "").lower()
    if want == "none":
        return None
    if want == "chrome":
        return "chrome" if find_chrome() else None
    if want == "weasyprint":
        return "weasyprint" if has_weasyprint() else None
    if has_weasyprint():
        return "weasyprint"
    return "chrome" if find_chrome() else None


def _chrome_pdf(chrome: str, html_path: Path, pdf_path: Path) -> str:
    err = _print_page(chrome, html_path, pdf_path)
    if "sandbox" in err.lower() and not pdf_path.is_file() and sys.platform.startswith("linux"):
        # Newer Ubuntu, and any root account, refuse the browser's sandbox. This only ever prints Callback's own local page.
        err = _print_page(chrome, html_path, pdf_path, ["--no-sandbox"])
    return err


def _print_page(chrome: str, html_path: Path, pdf_path: Path, extra: list[str] | None = None) -> str:
    with tempfile.TemporaryDirectory() as prof:
        cmd = [chrome, "--headless=new", "--disable-gpu", "--no-first-run", "--no-default-browser-check",
               "--disable-extensions", "--disable-background-networking", f"--user-data-dir={prof}",
               "--use-mock-keychain",  # throwaway profile: never ask the Mac keychain, which can hang a headless print
               "--no-pdf-header-footer", f"--print-to-pdf={pdf_path}", *(extra or []), html_path.resolve().as_uri()]
        proc = Tied(cmd, stderr=subprocess.PIPE)
        deadline, last, stable = time.monotonic() + 60, -1, 0
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                break
            size = pdf_path.stat().st_size if pdf_path.exists() else -1
            stable = stable + 1 if size > 1000 and size == last else 0
            last = size
            if stable >= 3:  # some Chrome builds keep running after writing the PDF
                break
            time.sleep(0.25)
        proc.terminate()
        return proc.stderr.read().decode("utf-8", "replace")


def html_to_pdf(html_path: Path, pdf_path: Path, engine: str | None = None) -> tuple[bool, str]:
    """Returns (ok, note). note is empty on success, else what went wrong or what to do by hand."""
    engine = engine or pdf_engine()
    if not engine:
        return False, NO_PDF
    if pdf_path.exists():
        pdf_path.unlink()
    err = ""
    if engine == "weasyprint":
        try:
            from weasyprint import HTML  # type: ignore
            HTML(filename=str(html_path)).write_pdf(str(pdf_path))
        except Exception as ex:
            err = f"weasyprint: {ex}"
    else:
        chrome = find_chrome()
        if not chrome:
            return False, NO_PDF
        err = _chrome_pdf(chrome, html_path, pdf_path)
    ok = pdf_path.is_file() and pdf_path.stat().st_size > 1000
    return ok, "" if ok else (err.strip()[-300:] or "PDF not written")


# ---------------------------------------------------------------- templates

_TAG = re.compile(r"\{\{(\{?)\s*([#^/!]?)\s*([\w.\-]+)\s*\}?\}\}")


def _lookup(stack: list, name: str):
    if name == ".":
        return stack[-1]
    parts = name.split(".")
    for ctx in reversed(stack):
        if isinstance(ctx, dict) and parts[0] in ctx:
            v = ctx[parts[0]]
            for p in parts[1:]:
                v = v.get(p) if isinstance(v, dict) else None
            return v
    return None


def _render(tpl: str, stack: list) -> str:
    out, i = [], 0
    while True:
        m = _TAG.search(tpl, i)
        if not m:
            out.append(tpl[i:])
            break
        out.append(tpl[i:m.start()])
        triple, kind, name = m.groups()
        if kind == "!" or kind == "/":
            i = m.end()
            continue
        if kind in ("#", "^"):
            pat = re.compile(r"\{\{\s*([#^/])\s*" + re.escape(name) + r"\s*\}\}")
            depth, j = 1, m.end()
            while True:
                n = pat.search(tpl, j)
                if not n:
                    raise ValueError(f"template: section '{name}' is not closed")
                depth += -1 if n.group(1) == "/" else 1
                if depth == 0:
                    break
                j = n.end()
            inner = tpl[m.end():n.start()]
            v = _lookup(stack, name)
            if kind == "#":
                if isinstance(v, list):
                    out += [_render(inner, stack + [item]) for item in v]
                elif v:
                    out.append(_render(inner, stack + [v] if isinstance(v, dict) else stack))
            elif not v:
                out.append(_render(inner, stack))
            i = n.end()
            continue
        v = _lookup(stack, name)
        s = "" if v is None or v is False else str(v)
        out.append(s if triple else html.escape(s))
        i = m.end()
    return "".join(out)


def render(tpl: str, ctx: dict) -> str:
    text = _render(tpl, [ctx])
    return re.sub(r"\n{3,}", "\n\n", text)


def template_path(name: str, prof: Profile | None = None) -> Path:
    """name: 'resume/classic', 'cover-letter', 'proof-of-work'. A copy under me/templates/ wins."""
    rel = Path(*f"{name}.html".split("/"))
    if prof is not None:
        own = Path(prof.root) / "templates" / rel
        if own.is_file():
            return own
    return paths.ROOT / "templates" / rel


def load_template(name: str, prof: Profile | None = None) -> str:
    return template_path(name, prof).read_text(encoding="utf-8")


# ---------------------------------------------------------------- wording rules

def _cap(s: str) -> str:
    return s[:1].upper() + s[1:] if s and s == s.lower() else s


def spell_out(skill: str) -> tuple[str, str, tuple[str, str] | None]:
    """'WMS' -> ('Warehouse Management System (WMS)', 'WMS', pair). The short form stays in brackets so a posting
    that uses either form matches. Returns (full, short, (short, long) or None)."""
    s = " ".join(str(skill).split())
    if not s or "(" in s:
        return _cap(s), _cap(s), None
    key = s.lower()
    for short, long in ats.SHORT_FORMS.items():
        if key == short.lower() or key == long.lower():
            return f"{long} ({short})", short, (short, long)
    for short, long in ats.SHORT_FORMS.items():
        m = re.search(r"(?<![A-Za-z0-9])" + re.escape(short) + r"(?![A-Za-z0-9])", s)
        if m and len(short) >= 2 and (short.isupper() or " " in short):
            return _cap(s[:m.start()] + f"{long} ({short})" + s[m.end():]), _cap(s), (short, long)
        m = re.search(r"(?<![A-Za-z0-9])" + re.escape(long) + r"(?![A-Za-z0-9])", s, re.I)
        if m:
            return _cap(s[:m.end()] + f" ({short})" + s[m.end():]), _cap(s[:m.start()] + short + s[m.end():]), (short, long)
    return _cap(s), _cap(s), None


def clean_name(s: str) -> str:
    return re.sub(r"\s*\(fictional\)", "", str(s or "")).strip()


def headline_for(rec, posting: str = "", job_title: str = "", skills: list[str] | None = None,
                 limit: int = HEADLINE_MAX) -> tuple[str, list[str]]:
    """A title the person held (the one closest to the role), at most `limit` characters, with an optional
    '| skill, skill' tail of record skills the posting names. Returns (headline, warnings)."""
    held = [t.strip() for t in rec.titles_held if t and t.strip()]
    warnings: list[str] = []
    if not held:
        if rec.field_plain:
            held = [rec.field_plain.strip()]
        else:
            return "", ["no title held in the record: add one under Headline before sending"]
    def stems(s: str) -> set[str]:
        return {w[:5] for w in claims.tokens(s)}
    want_title, want_post = stems(job_title), stems(posting)

    def score(t: str):
        tt = stems(t)
        return 2 * len(tt & want_title) + 0.5 * len(tt & want_post), -held.index(t)

    best = max(held, key=score)
    if len(best) > limit:
        if rec.field_plain and len(rec.field_plain) <= limit:
            best = rec.field_plain.strip()
        else:
            best = best[:limit].rsplit(" ", 1)[0]
            warnings.append(f"title held is over {limit} characters; cut to '{best}': check it still reads right")
    tail: list[str] = []
    for s in [_cap(x) for x in skills or []]:
        if len(tail) >= 3:
            break
        if s.lower() in best.lower():
            continue
        cand = best + " | " + ", ".join(tail + [s])
        if len(cand) <= limit:
            tail.append(s)
    return (best + (" | " + ", ".join(tail) if tail else "")), warnings


def must_haves(posting: str, prof: Profile, pack_keywords: list[str] | None = None, limit: int = 15) -> list[str]:
    """Skills, tools and tickets the posting names that are in the vocabulary (record skills, pack keywords, certs).
    Short and long forms count as the same term."""
    vocab = {s.lower(): s for s in prof.skills() + extra_tools(prof)}
    for k in pack_keywords or []:
        vocab.setdefault(str(k).lower(), str(k))
    for c in prof.record.certs:
        if c.get("name"):
            vocab.setdefault(clean_name(c["name"]).lower(), clean_name(c["name"]))
    low = " ".join((posting or "").split())
    hits = []
    for key in vocab:
        if key and ats.has_term(key, low):
            first = min((m.start() for f in ats._forms(key) for m in [ats.term_re(f).search(low)] if m), default=0)
            hits.append((first, key))
    hits.sort()
    return [k for _, k in hits][:limit]


def extra_tools(prof: Profile) -> list[str]:
    """Equipment and systems lines the record parser does not read as tools (e.g. '- Equipment and systems: ...')."""
    p = Path(prof.root) / "record.md"
    if not p.is_file():
        return []
    out = []
    for m in re.finditer(r"(?im)^-\s*(?:equipment|systems|machines|software)[^:\n]*:\s*(.+)$", p.read_text(encoding="utf-8")):
        out += [re.sub(r"\s*\(.*?\)", "", t).strip() for t in re.split(r";|,(?![^()]*\))", m.group(1)) if t.strip()]
    return out


def record_skills(prof: Profile) -> list[str]:
    seen, out = set(), []
    for s in prof.skills() + extra_tools(prof):
        if s and s.lower() not in seen and s.lower() not in ("none", "n/a"):
            seen.add(s.lower())
            out.append(s)
    return out


def relevance(line: str, post_toks: set[str]) -> float:
    t = set(claims.tokens(line))
    return len(t & post_toks) / (len(t) ** 0.5 or 1)


def expired(cert: dict, today: date | None = None) -> bool:
    today = today or date.today()
    m = re.match(r"(\d{1,2})/(\d{4})", str(cert.get("expires") or ""))
    if m:
        return (int(m.group(2)), int(m.group(1))) < (today.year, today.month)
    return "expired" in str(cert.get("status") or "").lower()


def usable(x: str) -> bool:
    """Only verified lines go out: no estimates, no skipped gaps, no notes to self."""
    low = x.lower()
    return bool(x.strip()) and not re.search(r"\bestimate\b|not used in writing|needs_you|needs you|skipped|\bunverified\b|^numbers?:", low)


def clean_line(x: str) -> str:
    x = re.sub(r"\s*\((?:source|verified|about \d)[^)]*\)\s*$", "", x).rstrip(".") + "."
    x = x[:1].upper() + x[1:]
    return re.sub(r";\s*(verified|unverified)\)", ")", x)


def cert_text(c: dict, today: date | None = None) -> str:
    name, _, _ = spell_out(clean_name(c.get("name", "")))
    bits = [clean_name(c.get("issuer", ""))] if c.get("issuer") and str(c.get("issuer")).lower() not in ("n/a", "none") else []
    if re.match(r"\d", str(c.get("expires", ""))):
        bits.append("expires " + mon_yyyy(c["expires"]))
    return name + (f" ({', '.join(bits)})" if bits else "")


# ---------------------------------------------------------------- plan

def plan_resume(prof: Profile, posting: str, max_bullets: int = 4, today: date | None = None,
                job_title: str = "", pack_keywords: list[str] | None = None) -> dict:
    rec = prof.record
    post_toks = set(claims.tokens(posting))
    jobs = []
    for j in rec.jobs:
        lines = [(relevance(x, post_toks) + 0.5, x) for x in j.results if usable(x)] + \
                [(relevance(x, post_toks), x) for x in j.duties if usable(x)]
        lines.sort(key=lambda t: -t[0])
        jobs.append({"title": j.title, "employer": clean_name(j.employer), "city": j.city,
                     "start": mon_yyyy(j.start), "end": mon_yyyy(j.end) or "Present",
                     "bullets": [clean_line(x) for _, x in lines[:max_bullets]],
                     "sources": [x for _, x in lines[:max_bullets]]})
    yrs = int(claims.years_in_record(rec, today))
    skills = record_skills(prof)
    mh = must_haves(posting, prof, pack_keywords)
    skills.sort(key=lambda s: 0 if s.lower() in mh else 1)
    spelled = [spell_out(s) for s in skills]
    glossary = sorted({f"{p[1]} {p[0]}" for _, _, p in spelled if p})
    headline, hl_warn = headline_for(rec, posting, job_title, [s for s in skills if s.lower() in mh])
    summary = rec.summary.strip().strip('"')
    derived: list[str] = []
    summary_source = "Summary (their words)"
    if not summary:
        bits = [rec.field_plain or headline.split(" | ")[0]]
        if yrs >= 1:
            bits.append(f"{yrs}+ years across {', '.join(dict.fromkeys(t for t in rec.titles_held[:3]))}")
            derived.append(str(yrs))
        if skills:
            bits.append("Tools and skills: " + ", ".join(s for s, _, _ in spelled[:5]))
        summary = ". ".join(b for b in bits if b) + "."
        summary_source = "built from: field in plain words, job dates, skills"
    certs = [c for c in rec.certs if c.get("name") and not expired(c, today) and "leave off" not in str(c.get("status", "")).lower()]
    cert_words = {w for c in certs for w in claims.tokens(clean_name(c.get("name", ""))) if len(w) > 3}
    certs_first = bool(certs) and bool(cert_words & post_toks)
    return {"headline": headline, "headline_warnings": hl_warn, "summary": summary, "summary_source": summary_source,
            "jobs": jobs, "education": rec.education, "certs": certs, "certs_first": certs_first,
            "certs_row": "; ".join(cert_text(c, today) for c in certs),
            "skills": skills, "skills_row": ", ".join(s for s, _, _ in spelled),
            "skills_row_short": ", ".join(s for _, s, _ in spelled), "glossary": glossary,
            "languages": rec.languages, "must_haves": mh, "derived_numbers": derived, "years": yrs}


# ---------------------------------------------------------------- fit to the page

# Cheapest loss first. Content steps never remove a job, a licence or a certification.
TIGHTEN = [
    ("base", "", None),
    ("tighter spacing", "body{line-height:1.25} h2{margin:8pt 0 3pt 0} h3{margin:4pt 0 0 0} li{margin:0} p{margin:0 0 2pt 0}", None),
    ("smaller font and margins", "@page{margin:0.45in 0.5in} body{font-size:10pt}", None),
    ("fewer bullets on older jobs", "", lambda p: [j.update(bullets=j["bullets"][:2]) for j in p["jobs"][2:]]),
    ("short forms in Skills", "", lambda p: p.update(skills_row=p["skills_row_short"])),
    ("fewer bullets", "", lambda p: [j.update(bullets=j["bullets"][:3 if i < 2 else 1]) for i, j in enumerate(p["jobs"])]),
    ("smallest font", "body{font-size:9.5pt;line-height:1.2} h1{font-size:16pt} h2{margin:6pt 0 2pt 0}", None),
]


def tightened(plan: dict, level: int) -> tuple[dict, str]:
    p = copy.deepcopy(plan)
    css = []
    for _, c, fn in TIGHTEN[: level + 1]:
        if c:
            css.append(c)
        if fn:
            fn(p)
    return p, ("<style>" + " ".join(css) + "</style>" if css else "")


def paper_for(prof: Profile) -> str:
    pref = str((prof.answers.get("preferences") or {}).get("paper") or "").lower()
    if pref in ("letter", "a4"):
        return "letter" if pref == "letter" else "A4"
    from .essentials import country_code
    addrs = (prof.answers.get("identity") or {}).get("addresses") or []
    countries = (prof.answers.get("places") or {}).get("countries") or []
    said = [a.get("country") for a in addrs if isinstance(a, dict)] if isinstance(addrs, list) else []
    said += [(prof.search or {}).get("country"), *(countries if isinstance(countries, list) else [countries])]
    said += [p.get("country") for p in (prof.search or {}).get("places") or [] if isinstance(p, dict)]
    country = next((str(c) for c in said if c), "")
    return "letter" if (country_code(country.replace(".", "")) or "") in ("US", "CA") else "A4"


def estimate_pages(plan: dict, style: str = "classic", level: int = 0, paper: str = "letter") -> float:
    """Rough page count from text length, for when no PDF maker is installed."""
    fs = {"classic": 10.5, "modern": 10.3, "compact": 10.0}.get(style, 10.5)
    lh = {"compact": 1.26}.get(style, 1.35)
    margin = {"compact": 0.47}.get(style, 0.6)
    if level >= 1:
        lh = 1.25
    if level >= 2:
        fs, margin = min(fs, 10.0), 0.47
    if level >= 6:
        fs, lh = 9.5, 1.2
    width_in = (8.5 if paper == "letter" else 8.27) - 2 * margin
    cpl = width_in * 72 / (fs * (0.5 if style != "classic" else 0.53))
    page_h = ((11.0 if paper == "letter" else 11.69) - 2 * margin) * 72
    lines = 5.0  # name, headline, contact
    def para(s: str, indent: int = 0) -> float:
        return max(1, math.ceil((len(s) + indent) / cpl))
    sections = 0
    if plan.get("summary"):
        sections += 1
        lines += para(plan["summary"])
    sections += 1
    for j in plan["jobs"]:
        lines += 2.3 + sum(para(b, 4) for b in j["bullets"])
    if plan.get("education"):
        sections += 1
        lines += len(plan["education"]) * 1.1
    for key in ("certs_row", "skills_row"):
        if plan.get(key):
            sections += 1
            lines += para(plan[key])
    if plan.get("languages"):
        sections += 1
        lines += 1
    lines += sections * (2.2 if level == 0 else 1.6)
    return round(lines * fs * lh / page_h, 2)


def choose_style(prof: Profile, plan: dict, paper: str) -> str:
    pref = str((prof.answers.get("preferences") or {}).get("resume_style") or "").lower()
    if pref in STYLES:
        return pref
    if estimate_pages(plan, "classic", 0, paper) > 1.0 and len(plan["jobs"]) >= 4:
        return "compact"
    field = (prof.answers.get("field") or {}).get("pack") or (prof.answers.get("goal") or {}).get("field_pack") or ""
    return "modern" if str(field) in MODERN_PACKS else "classic"


# ---------------------------------------------------------------- HTML

def display_name(prof: Profile) -> str:
    """Name for documents: preferred first name with the family name ('Tom Wren'), else the legal or record name."""
    ident = prof.answers.get("identity") or {}
    legal, pref = str(ident.get("legal_name") or "").strip(), str(ident.get("preferred_name") or "").strip()
    if pref and " " not in pref and legal and " " in legal:
        return f"{pref} {legal.split()[-1]}"
    return pref or legal or prof.record.name or prof.name or ""


def _contact_ctx(prof: Profile) -> dict:
    c = prof.contact()
    return {"city": c.get("city") or "", "phone": c.get("phone") or "", "email": c.get("email") or "",
            "links": [x for x in (c.get("links") or []) if x]}


def resume_context(prof: Profile, plan: dict, paper: str = "letter", tighten_css: str = "") -> dict:
    edu = []
    for ed in plan.get("education") or []:
        cred = ", ".join(x for x in [ed.get("credential"), ed.get("field")] if x)
        dates = ed.get("dates") or ""
        end = mon_yyyy(re.split(r"\s+(?:to|-|–)\s+", dates)[-1].strip()) if dates else ""
        edu.append({"credential": cred or clean_name(ed.get("school", "")), "school": clean_name(ed.get("school", "")) if cred else "",
                    "place": ed.get("city") or "", "end": end})
    jobs = [dict(j, has_bullets=bool(j["bullets"])) for j in plan["jobs"]]
    langs = ", ".join(f"{l.get('language')} ({l.get('level')})" if l.get("level") else str(l.get("language"))
                      for l in plan.get("languages") or [] if l.get("language"))
    ctx = {"lang": "en", "paper": paper, "tighten_css": tighten_css, "name": display_name(prof),
           "headline": plan["headline"], "summary": plan.get("summary", ""), "jobs": jobs, "education": edu,
           "has_education": bool(edu), "certs_row": plan.get("certs_row", ""),
           "certs_top": bool(plan.get("certs_row")) and plan.get("certs_first", False),
           "certs_bottom": bool(plan.get("certs_row")) and not plan.get("certs_first", False),
           "skills_row": plan.get("skills_row", ""), "languages_row": langs}
    ctx.update(_contact_ctx(prof))
    return ctx


def resume_html(prof: Profile, plan: dict, style: str = "classic", level: int = 0, paper: str | None = None) -> str:
    p, css = tightened(plan, level)
    tpl = load_template(f"resume/{style if style in STYLES else 'classic'}", prof)
    return render(tpl, resume_context(prof, p, paper or paper_for(prof), css))


def section_heads(html_text: str) -> list[str]:
    return [h for h in ats.headings(html_text) if not re.search(r"<", h)][1:]  # skip the name (h1)


def fit_resume(prof: Profile, plan: dict, out_dir: Path, style: str, max_pages: int = 1, make_pdf: bool = True,
               paper: str = "letter") -> dict:
    """Render, PDF and tighten until the page limit holds. Writes resume.html (and resume.pdf)."""
    rpath, pdf = out_dir / "resume.html", out_dir / "resume.pdf"
    engine = pdf_engine() if make_pdf else None
    est = [estimate_pages(tightened(plan, lv)[0], style, lv, paper) for lv in range(len(TIGHTEN))]
    start = next((lv for lv, e in enumerate(est) if e <= max_pages * 0.97), len(TIGHTEN) - 1)
    log: list[str] = []
    if not engine:
        level = start
        rpath.write_text(resume_html(prof, plan, style, level, paper), encoding="utf-8")
        log.append(f"no PDF maker: estimated {est[level]} page(s) at step '{TIGHTEN[level][0]}'")
        return {"html": rpath, "pdf": None, "pdf_ok": False, "note": NO_PDF if make_pdf else "PDF skipped",
                "level": level, "pages": None, "estimated_pages": est[level], "log": log, "engine": None,
                "plan": tightened(plan, level)[0]}
    level = max(0, start - 1)
    pages, ok, note = None, False, ""
    while True:
        rpath.write_text(resume_html(prof, plan, style, level, paper), encoding="utf-8")
        ok, note = html_to_pdf(rpath, pdf, engine)
        if not ok:
            log.append(f"PDF failed at step '{TIGHTEN[level][0]}': {note}")
            break
        pages = ats.pdf_pages(pdf)
        log.append(f"step '{TIGHTEN[level][0]}': {pages} page(s)")
        if pages is None or pages <= max_pages or level >= len(TIGHTEN) - 1:
            if pages and pages > max_pages:
                log.append(f"still {pages} pages after every step: try the compact template, or allow {pages} pages in preferences")
            break
        level += 1
    return {"html": rpath, "pdf": pdf if ok else None, "pdf_ok": ok, "note": note, "level": level, "pages": pages,
            "estimated_pages": est[level], "log": log, "engine": engine, "plan": tightened(plan, level)[0]}


# ---------------------------------------------------------------- cover letter

def cover_parts(prof: Profile, plan: dict, job: dict, research_line: str = "") -> dict:
    ow = (prof.answers.get("own_words") or {})
    why = ow.get("why_this_work") or ow.get("why") or ""
    proofs = []
    for i, j in enumerate(plan["jobs"][:2]):
        for b in j["bullets"][: 3 if i == 0 else 2]:
            proofs.append((j, b))
    opening = f"I am applying for the {job.get('title')} role at {job.get('company')}."
    if why:
        opening += f" {str(why).strip()}"
    blocks: list[dict] = [{"text": opening}]
    summary = str(getattr(prof.record, "summary", "") or "").strip().strip('"').strip()
    if summary and summary.lower() not in opening.lower():
        blocks.append({"text": summary if summary.endswith((".", "!", "?")) else summary + "."})
    groups: dict[tuple, list[str]] = {}
    for j, b in proofs:
        groups.setdefault((j["title"], j["employer"]), []).append(b)
    for (title, employer), bs in groups.items():
        blocks.append({"text": f"From my work as {title} at {employer}:"})
        blocks.append({"is_list": True, "items": bs})
    have = [spell_out(x)[0] for x in plan.get("skills", []) if x.lower() in plan.get("must_haves", [])][:6]
    if have:
        listed = have[0] if len(have) == 1 else ", ".join(have[:-1]) + " and " + have[-1]
        blocks.append({"text": f"Of the skills in your posting, I have: {listed}.", "sourced": "skills"})
    if plan.get("certs"):
        blocks.append({"text": "I hold: " + "; ".join(cert_text(c) for c in plan["certs"][:4]) + ".", "sourced": "certifications"})
    for label, key in (("What I am proudest of", "proudest_of"), ("How I work", "short_bio")):
        val = str(ow.get(key) or "").strip()
        if val:
            blocks.append({"text": f"{label}: {val[0].upper() + val[1:]}" + ("" if val.endswith((".", "!", "?")) else ".")})
    if research_line:
        blocks.append({"text": research_line})
    start = (prof.answers.get("schedule") or {}).get("earliest_start")
    close = "I would welcome a conversation about the role."
    if start:
        close = f"I can start {start}. " + close
    blocks.append({"text": close})
    return {"salutation": f"Dear {job.get('contact') or 'Hiring Team'},", "blocks": blocks, "closing": "Sincerely,"}


def _blocks_text(parts: dict, name: str) -> list[str]:
    body = [parts["salutation"], ""]
    for b in parts["blocks"]:
        if b.get("is_list"):
            body += [f"- {x}" for x in b["items"]] + [""]
        else:
            body += [b["text"], ""]
    return body + [parts["closing"], name]


def cover_text(prof: Profile, plan: dict, job: dict, research_line: str = "", today: date | None = None) -> str:
    c = prof.contact()
    name = display_name(prof)
    parts = cover_parts(prof, plan, job, research_line)
    head = [name, " · ".join(x for x in [c.get("city"), c.get("email"), c.get("phone")] if x), "",
            (today or date.today()).strftime("%B %d, %Y"), "", str(job.get("company") or ""), f"Re: {job.get('title')}", ""]
    text = "\n".join(head + _blocks_text(parts, name)) + "\n"
    return re.sub(r"(From my work as [^\n]*:)\n\n", r"\1\n", text)


def cover_paste_text(text: str) -> str:
    """The letter from the greeting on, for forms that ask for cover letter text in a box."""
    i = text.find("Dear ")
    return text[i:] if i >= 0 else text


def cover_html(text: str, name: str, prof: Profile | None = None, job: dict | None = None, style: str = "classic",
               paper: str = "letter", parts: dict | None = None, today: date | None = None) -> str:
    """With prof and job, renders templates/cover-letter.html; else a plain page from the text."""
    if prof is None or job is None:
        paras = "".join(f"<p>{html.escape(p)}</p>" if p.strip() else "" for p in text.split("\n"))
        return (f"<!DOCTYPE html>\n<html lang=\"en\"><head><meta charset=\"utf-8\"><title>{html.escape(name)} Cover Letter</title>"
                f"<style>body{{font-family: Arial, Helvetica, sans-serif; font-size: 11pt; line-height: 1.45}} p{{margin:0 0 6pt 0}}</style>"
                f"</head><body>{paras}</body></html>\n")
    parts = parts or {}
    blocks = [{"text": parts.get("salutation", "")}] + list(parts.get("blocks", []))
    ctx = {"lang": "en", "paper": paper, "name": name, "date": (today or date.today()).strftime("%B %d, %Y"),
           "recipient": job.get("contact") or "", "company": job.get("company") or "", "role": job.get("title") or "",
           "blocks": blocks, "closing": parts.get("closing", "Sincerely,"),
           "tighten_css": f"<style>body{{font-family: {FONT_OF.get(style, FONT_OF['modern'])};}}</style>"}
    ctx.update(_contact_ctx(prof))
    return render(load_template("cover-letter", prof), ctx)


# ---------------------------------------------------------------- proof of work

def proof_rows(prof: Profile) -> list[dict]:
    """Rows of the record's 'Proof of work' table that the person cleared for sharing."""
    p = Path(prof.root) / "record.md"
    if not p.is_file():
        return []
    sec = re.search(r"(?ims)^##\s+proof of work[^\n]*\n(.*?)(?=^##\s|\Z)", p.read_text(encoding="utf-8"))
    if not sec:
        return []
    rows = [l for l in sec.group(1).splitlines() if l.strip().startswith("|")]
    if len(rows) < 3:
        return []
    head = [h.strip().lower() for h in rows[0].strip().strip("|").split("|")]
    out = []
    for r in rows[2:]:
        d = dict(zip(head, [c.strip() for c in r.strip().strip("|").split("|")]))
        cleared = next((v for k, v in d.items() if k.startswith("cleared")), "")
        if str(cleared).lower().startswith(("y", "true")) and d.get("item"):
            out.append({"item": d.get("item", ""), "shows": next((v for k, v in d.items() if k.startswith("what")), ""),
                        "link": next((v for k, v in d.items() if k.startswith("link")), "")})
    return out


def proof_page(prof: Profile, out_dir: Path, make_pdf: bool = True, today: date | None = None) -> dict:
    """One page of proof for fields without a portfolio. Writes proof.html (and proof.pdf)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    plan = plan_resume(prof, "", max_bullets=3, today=today)
    rec = prof.record
    jobs = []
    for j, pj in zip(rec.jobs, plan["jobs"]):
        res = [clean_line(x) for x in j.results if usable(x)][:3]
        bullets = res or pj["bullets"][:2]
        jobs.append(dict(pj, bullets=bullets, has_bullets=bool(bullets)))
    ctx = resume_context(prof, plan, paper_for(prof))
    ctx.update(jobs=jobs, proof=proof_rows(prof), has_proof=bool(proof_rows(prof)))
    out = out_dir / "proof.html"
    out.write_text(render(load_template("proof-of-work", prof), ctx), encoding="utf-8")
    pdf_ok, note = (False, "PDF skipped")
    if make_pdf:
        pdf_ok, note = html_to_pdf(out, out_dir / "proof.pdf")
    s = ats.check_structure(out.read_text(encoding="utf-8"))
    return {"html": str(out), "pdf": pdf_ok, "pdf_note": note, "score": s["score"], "items": len(ctx["proof"]),
            "note": "" if ctx["proof"] else "No proof items cleared for sharing yet: fill the Proof of work table in record.md (/portfolio)."}


# ---------------------------------------------------------------- claims table

def claims_rows(prof: Profile, plan: dict) -> list[dict]:
    """Every resume line with the record line it comes from."""
    rec = prof.record
    rows = []

    def row(section, line, source, ok=True):
        rows.append({"section": section, "line": line, "source": source, "verdict": "ok" if ok else "no source: cut or ask"})

    head = plan["headline"].split(" | ")
    held = [t.lower() for t in rec.titles_held] + ([rec.field_plain.lower()] if rec.field_plain else [])
    row("headline", plan["headline"], f"Headline: titles held / field in plain words: {head[0]}",
        bool(head[0]) and any(head[0].lower() == h or head[0].lower() in h for h in held))
    row("summary", plan["summary"], plan.get("summary_source", "Summary (their words)"))
    for j, rj in zip(plan["jobs"], rec.jobs):
        row("experience", f"{j['title']}, {j['employer']} | {j['start']} – {j['end']}",
            f"Experience: {rj.employer} | Title: {rj.title} | Dates: {rj.start} to {rj.end}")
        for b in j["bullets"]:
            src, score = claims.best_source(b, rec)
            row("experience", b, src, score >= 0.6)
    for ed in plan.get("education") or []:
        row("education", ", ".join(x for x in [ed.get("credential"), ed.get("field"), clean_name(ed.get("school", ""))] if x),
            f"Education: {ed.get('school', '')}")
    for c in plan.get("certs") or []:
        row("certifications", cert_text(c), f"Certifications table: {c.get('name')} | {c.get('issuer', '')} | expires {c.get('expires', '')}")
    rec_skill_names = {s.get("skill", "").lower() for s in rec.skills}
    for s in plan.get("skills") or []:
        full, short, pair = spell_out(s)
        where = "Skills table" if s.lower() in rec_skill_names else "Tools, equipment and systems in Experience"
        row("skills", full, f"{where}: {s}" + (f" (spelled out: {pair[0]} = {pair[1]})" if pair else ""))
    for l in plan.get("languages") or []:
        if l.get("language"):
            row("languages", f"{l.get('language')} ({l.get('level')})", f"Languages table: {l.get('language')}")
    return rows


# ---------------------------------------------------------------- tailor

def safe(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "-", s or "").strip("-")[:40] or "x"


def _max_pages(prof: Profile, given: int | None) -> int:
    if given:
        return given
    v = (prof.answers.get("preferences") or {}).get("resume_pages")
    try:
        return max(1, min(3, int(v)))
    except (TypeError, ValueError):
        return 1


def tailor(prof: Profile, job: dict, out_dir: Path, research_line: str = "", today: date | None = None,
           pack_keywords: list[str] | None = None, make_pdf: bool = True, style: str | None = None,
           max_pages: int | None = None, min_score: int = 90) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    posting = f"{job.get('title', '')}\n{job.get('company', '')}\n{job.get('description', '')}"
    (out_dir / "posting.txt").write_text(posting, encoding="utf-8")
    paper = paper_for(prof)
    pages_limit = _max_pages(prof, max_pages)
    plan = plan_resume(prof, posting, today=today, job_title=job.get("title", ""), pack_keywords=pack_keywords)
    style = style if style in STYLES else choose_style(prof, plan, paper)
    fit = fit_resume(prof, plan, out_dir, style, pages_limit, make_pdf, paper)
    final_plan = fit["plan"]
    rhtml = (out_dir / "resume.html").read_text(encoding="utf-8")
    name = display_name(prof)

    parts = cover_parts(prof, final_plan, job, research_line)
    ctext = cover_text(prof, final_plan, job, research_line, today)
    (out_dir / "cover.md").write_text(ctext, encoding="utf-8")
    (out_dir / "cover.txt").write_text(cover_paste_text(ctext), encoding="utf-8")
    (out_dir / "cover.html").write_text(cover_html(ctext, name, prof, job, style, paper, parts, today), encoding="utf-8")

    # claims: every resume line traces to the record
    rows = claims_rows(prof, final_plan)
    from . import yamlite as _y
    said = _y.dump(prof.answers) if prof.answers else ""
    said += "\n" + " ".join(final_plan["glossary"]) + " " + " ".join(final_plan["derived_numbers"])
    said += "\n" + " ".join(extra_tools(prof)) + " " + " ".join(clean_name(c.get("issuer", "")) for c in prof.record.certs)
    c0 = prof.contact()
    resume_txt = ats.visible_text(rhtml)
    for v in list(c0.values()) + list(c0.get("links") or []):
        if isinstance(v, str) and v:
            resume_txt = resume_txt.replace(v, " ")
    resume_txt = re.sub(r"\b(?:%s) \d{4}\b" % "|".join(MONTHS), " ", resume_txt)
    for ed in prof.record.education:  # credential names ("Ontario Secondary School Diploma") are not school claims
        for key in ("credential", "field"):
            if ed.get(key):
                resume_txt = resume_txt.replace(str(ed[key]), " ")
    findings = claims.check(resume_txt, prof.record, prof.facts, posting=posting, target_company=job.get("company", ""),
                            headline=final_plan["headline"], today=today, extra_text=said)
    cover_body = ctext.split("Dear", 1)[-1]
    for b in parts["blocks"]:  # lists of record skills and certificates: sourced row by row in the claims table
        if b.get("sourced"):
            cover_body = cover_body.replace(b["text"], " ")
    rf = out_dir / "research.md"  # cited employer notes (playbook 06): their details may be quoted
    research = rf.read_text(encoding="utf-8") if rf.is_file() else ""
    cover_findings = claims.check(cover_body, prof.record, prof.facts, posting=posting, target_company=job.get("company", ""),
                                  cited=bool(research_line or research), today=today, extra_text=said,
                                  research=(research + "\n" + research_line).strip())
    # the cover may name the employer and role; those are not claims about the person
    cover_findings = [f for f in cover_findings if not (f.rule == "posting_only" and f.match in claims.tokens(f"{job.get('title')} {job.get('company')}"))]
    errors = [f for f in findings + cover_findings if f.severity == "error"] + [r for r in rows if r["verdict"] != "ok"]
    words = len(re.findall(r"\b\w+\b", ctext.split("Dear", 1)[-1]))
    cover_warnings = []
    if words < 150:
        cover_warnings.append(f"cover letter is {words} words (aim for 150 to 250): add why this work matters to you in own_words, or a researched line")
    elif words > 250:
        cover_warnings.append(f"cover letter is {words} words (aim for 150 to 250)")
    if len(final_plan["headline"]) > HEADLINE_MAX:
        errors.append({"rule": "headline", "match": final_plan["headline"]})

    md = ["# Claims table", "", f"Role: {job.get('title')} at {job.get('company')}", "",
          "Every line on the resume and the record line it comes from.", "",
          "| Section | Resume line | Record source | Verdict |", "|---|---|---|---|"]
    for r in rows:
        md.append(f"| {r['section']} | {r['line'].replace('|', '/')} | {r['source'].replace('|', '/')[:140]} | {r['verdict']} |")
    md += ["", "## Claims check", ""]
    allf = [("resume", f) for f in findings] + [("cover", f) for f in cover_findings]
    md += [f"- {where}: {f.severity} {f.rule}: `{f.match}` ({f.message})" for where, f in allf] or ["- no findings"]
    md += [f"- headline: {w}" for w in final_plan["headline_warnings"]]
    md += [f"- cover: {w}" for w in cover_warnings]
    rec_text = (Path(prof.root) / "record.md").read_text(encoding="utf-8") if (Path(prof.root) / "record.md").is_file() else ""
    backed = [k for k in final_plan["must_haves"] if ats.has_term(k, rec_text)]
    unbacked = [k for k in final_plan["must_haves"] if k not in backed]
    md += ["", f"Must-haves found in the posting and backed by the record: {', '.join(backed) or 'none'}"]
    if unbacked:
        md += [f"Must-haves in the posting that your record does not show (never added): {', '.join(unbacked)}"]
    (out_dir / "claims.md").write_text("\n".join(md) + "\n", encoding="utf-8")

    pdf_ok, pdf_note = fit["pdf_ok"], fit["note"]
    pdf = out_dir / "resume.pdf"
    if pdf_ok:
        html_to_pdf(out_dir / "cover.html", out_dir / "cover.pdf", fit["engine"])
    c = prof.contact()
    expect = [x for x in [name, c.get("phone"), c.get("email")] if x]  # same order as the contact line
    jobs = [{"title": j["title"], "employer": j["employer"], "start": j["start"]} for j in final_plan["jobs"]]
    from .claims import record_blob
    gate = ats.gate(out_dir / "resume.html", pdf if pdf_ok else None, expect, None, min_score=min_score,
                    max_pages=pages_limit, posting=posting, record_text=record_blob(prof.record) + " " + " ".join(extra_tools(prof)),
                    extra_terms=list(pack_keywords or []) + record_skills(prof), jobs=jobs, section_heads=section_heads(rhtml))
    if not pdf_ok:
        gate["parse"] = {"ok": None, "note": pdf_note, "pages": None, "max_pages": pages_limit}
        if fit.get("estimated_pages") and fit["estimated_pages"] > pages_limit:
            gate["parse"]["note"] += f" Estimated {fit['estimated_pages']} pages: check the printed length."
    rep = [f"Template: {style}. Paper: {paper}. Page limit: {pages_limit}. PDF maker: {fit['engine'] or 'none'}.",
           "Fit: " + "; ".join(fit["log"]), ats.report(gate, prof.guidance)]
    (out_dir / "ats.txt").write_text("\n".join(rep) + "\n", encoding="utf-8")

    first, last = (name.split(" ", 1) + [""])[:2]
    final_names = {"resume": f"{safe(first)}-{safe(last)}-Resume-{safe(job.get('company'))}.pdf",
                   "cover": f"{safe(first)}-{safe(last)}-Cover-{safe(job.get('company'))}.pdf"}
    if pdf_ok:
        shutil.copy(pdf, out_dir / final_names["resume"])
        if (out_dir / "cover.pdf").is_file():
            shutil.copy(out_dir / "cover.pdf", out_dir / final_names["cover"])
    kw = gate.get("keywords") or {}
    result = {"job": {k: job.get(k) for k in ("id", "company", "title", "url", "apply_url", "ats", "dedupe_key")},
              "ready": not errors and gate["pass"], "claims_errors": len(errors), "ats_pass": gate["pass"],
              "ats_score": (gate.get("structure") or {}).get("score"), "pdf": pdf_ok, "pdf_note": pdf_note,
              "cover_words": words, "cover_warnings": cover_warnings, "keywords": kw,
              "files": final_names if pdf_ok else {}, "dir": str(out_dir), "style": style, "paper": paper,
              "pages": fit["pages"], "max_pages": pages_limit, "fit": fit["log"], "headline": final_plan["headline"],
              "headline_warnings": final_plan["headline_warnings"], "engine": fit["engine"]}
    (out_dir / "pack.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    return result


def parts_from_text(text: str) -> dict:
    """Turn an edited cover.md back into template parts: greeting, paragraphs and bullet lists, closing."""
    body = text[text.find("Dear"):] if "Dear" in text else text
    lines = body.splitlines()
    salutation = lines[0].strip() if lines else "Dear Hiring Team,"
    closing, blocks, para, items = "Sincerely,", [], [], []

    def flush():
        nonlocal para, items
        if para:
            blocks.append({"text": " ".join(para)})
        if items:
            blocks.append({"is_list": True, "items": items})
        para, items = [], []
    for ln in lines[1:]:
        t = ln.strip()
        if re.match(r"^(sincerely|regards|kind regards|best regards|thank you),?$", t, re.I):
            closing = t
            break
        if not t:
            flush()
        elif t.startswith(("- ", "* ")):
            if para:
                flush()
            items.append(t[2:].strip())
        else:
            if items:
                flush()
            para.append(t)
    flush()
    return {"salutation": salutation, "blocks": blocks, "closing": closing}


def rebuild_cover(prof: Profile, job: dict, out_dir: Path, today: date | None = None, make_pdf: bool = True) -> dict:
    """After the cover letter text is edited in cover.md: check every claim again, then remake cover.txt, cover.html
    and the PDFs from it. Returns {"errors": [...], "words": n, "pdf": bool}."""
    out_dir = Path(out_dir)
    text = (out_dir / "cover.md").read_text(encoding="utf-8")
    pf = out_dir / "posting.txt"
    posting = pf.read_text(encoding="utf-8") if pf.is_file() else ""
    from . import yamlite as _y
    said = (_y.dump(prof.answers) if prof.answers else "") + "\n" + " ".join(extra_tools(prof))
    said += " " + " ".join(clean_name(c.get("issuer", "")) + " " + clean_name(c.get("name", "")) for c in prof.record.certs)
    rf = out_dir / "research.md"
    research = rf.read_text(encoding="utf-8") if rf.is_file() else ""
    body = text.split("Dear", 1)[-1]
    found = claims.check(body, prof.record, prof.facts, posting=posting, target_company=job.get("company", ""),
                         cited=bool(research), today=today, extra_text=said, research=research)
    found = [f for f in found if not (f.rule == "posting_only" and f.match in claims.tokens(f"{job.get('title')} {job.get('company')}"))]
    errors = [f"{f.rule}: {f.match} ({f.message})" for f in found if f.severity == "error"]
    words = len(re.findall(r"\b\w+\b", body))
    (out_dir / "cover.txt").write_text(cover_paste_text(text), encoding="utf-8")
    paper = paper_for(prof)
    style = "classic"
    pj = out_dir / "pack.json"
    if pj.is_file():
        try:
            style = json.loads(pj.read_text()).get("style") or style
        except ValueError:
            pass
    parts = parts_from_text(text)
    (out_dir / "cover.html").write_text(cover_html(text, display_name(prof), prof, job, style, paper, parts, today), encoding="utf-8")
    ok = False
    if make_pdf and not errors:
        ok, _ = html_to_pdf(out_dir / "cover.html", out_dir / "cover.pdf")
        if ok:
            first, last = (display_name(prof).split(" ", 1) + [""])[:2]
            shutil.copy(out_dir / "cover.pdf", out_dir / f"{safe(first)}-{safe(last)}-Cover-{safe(job.get('company'))}.pdf")
    elif errors:
        for stale in list(out_dir.glob("*Cover*.pdf")) + [out_dir / "cover.pdf"]:
            if stale.is_file():
                stale.unlink()  # never leave an old PDF that no longer matches the text
    return {"errors": errors, "words": words, "pdf": ok}


# ---------------------------------------------------------------- template check

def check_templates(min_score: int = 95) -> list[dict]:
    """Render every resume template and the proof page with each demo persona; each must score >= min_score."""
    from .profile import load
    rows = []
    for style in STYLES:
        s = ats.check_structure((paths.ROOT / "templates" / "resume" / f"{style}.html").read_text(encoding="utf-8"), template=True)
        rows.append({"template": f"resume/{style}", "persona": "(raw)", "score": s["score"],
                     "pass": s["score"] >= min_score and not s["critical"], "problems": s["critical"] + s["issues"]})
    personas = sorted(p for p in (paths.ROOT / "examples").glob("demo-persona-*") if (p / "record.md").is_file())
    for d in personas:
        prof = load(d)
        plan = plan_resume(prof, "")
        for style in STYLES:
            s = ats.check_structure(resume_html(prof, plan, style))
            rows.append({"template": f"resume/{style}", "persona": d.name.replace("demo-persona-", ""), "score": s["score"],
                         "pass": s["score"] >= min_score and not s["critical"], "problems": s["critical"] + s["issues"]})
        with tempfile.TemporaryDirectory() as t:
            r = proof_page(prof, Path(t), make_pdf=False)
        rows.append({"template": "proof-of-work", "persona": d.name.replace("demo-persona-", ""), "score": r["score"],
                     "pass": r["score"] >= min_score, "problems": []})
    return rows
