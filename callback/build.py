"""Build a tailored resume and cover letter from the record only, then PDF them.

tailor(prof, job, out_dir) writes:
  posting.txt, resume.html, resume.pdf, cover.md, cover.html, cover.pdf, claims.md, ats.txt, pack.json
and returns a result dict with "ready" True only when the claims check has no errors and the ATS gate passes.
Nothing is taken from the posting except the order of lines (most relevant first) and the coverage report.
"""
from __future__ import annotations

import html
import json
import os
import platform
import re
import shutil
import subprocess
import tempfile
from datetime import date
from pathlib import Path

from . import ats, claims, paths, yamlite
from .profile import MONTHS, Profile, mon_yyyy

CHROME_CANDIDATES = [
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
]


def find_chrome() -> str | None:
    env = os.environ.get("CALLBACK_CHROME")
    if env and Path(env).exists():
        return env
    for name in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "chrome", "msedge"):
        p = shutil.which(name)
        if p:
            return p
    for p in CHROME_CANDIDATES:
        if Path(p).exists():
            return p
    return None


def html_to_pdf(html_path: Path, pdf_path: Path) -> tuple[bool, str]:
    chrome = find_chrome()
    if not chrome:
        return False, "No Chrome, Chromium or Edge found. Open the .html file in a browser and print it to PDF (margins on, headers off)."
    import time
    if pdf_path.exists():
        pdf_path.unlink()
    with tempfile.TemporaryDirectory() as prof:
        cmd = [chrome, "--headless=new", "--disable-gpu", "--no-first-run", "--no-default-browser-check",
               "--disable-extensions", "--disable-background-networking", f"--user-data-dir={prof}",
               "--no-pdf-header-footer", f"--print-to-pdf={pdf_path}", html_path.resolve().as_uri()]
        proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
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
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
        err = (proc.stderr.read() if proc.stderr else "") or ""
    ok = pdf_path.is_file() and pdf_path.stat().st_size > 1000
    return ok, "" if ok else (err.strip()[-300:] or "PDF not written")


# ---------------------------------------------------------------- selection

def must_haves(posting: str, prof: Profile, pack_keywords: list[str] | None = None, limit: int = 15) -> list[str]:
    """Skills, tools and tickets the posting names that are in the vocabulary (record skills + pack keywords)."""
    vocab = set(s.lower() for s in prof.skills())
    vocab |= {k.lower() for k in (pack_keywords or [])}
    for c in prof.record.certs:
        if c.get("name"):
            vocab.add(c["name"].lower())
    p = " " + " ".join(posting.lower().split()) + " "
    hits = [v for v in vocab if v and re.search(r"(?<![a-z0-9])" + re.escape(v) + r"(?![a-z0-9])", p)]
    hits.sort(key=lambda v: p.find(v))
    return hits[:limit]


def relevance(line: str, post_toks: set[str]) -> float:
    t = set(claims.tokens(line))
    return len(t & post_toks) / (len(t) ** 0.5 or 1)


def expired(cert: dict, today: date | None = None) -> bool:
    today = today or date.today()
    m = re.match(r"(\d{1,2})/(\d{4})", str(cert.get("expires") or ""))
    if m:
        return (int(m.group(2)), int(m.group(1))) < (today.year, today.month)
    return "expired" in str(cert.get("status") or "").lower()


def plan_resume(prof: Profile, posting: str, max_bullets: int = 4, today: date | None = None) -> dict:
    rec = prof.record
    post_toks = set(claims.tokens(posting))
    headline = rec.titles_held[0] if rec.titles_held else rec.field_plain
    jobs = []
    def usable(x: str) -> bool:
        """Only verified lines go out: no estimates, no skipped gaps, no notes to self."""
        low = x.lower()
        return bool(x.strip()) and not re.search(r"\bestimate\b|not used in writing|needs_you|needs you|skipped|\bunverified\b|^numbers?:", low)

    for j in rec.jobs:
        lines = [(relevance(x, post_toks) + 0.5, x) for x in j.results if usable(x)] + \
                [(relevance(x, post_toks), x) for x in j.duties if usable(x)]
        lines.sort(key=lambda t: -t[0])
        jobs.append({"title": j.title, "employer": re.sub(r"\s*\(fictional\)", "", j.employer), "city": j.city,
                     "start": mon_yyyy(j.start), "end": mon_yyyy(j.end) or "Present",
                     "bullets": [re.sub(r"\s*\((?:source|verified|about \d)[^)]*\)\s*$", "", x).rstrip(".") + "." for _, x in lines[:max_bullets]]})
    for job in jobs:
        job["bullets"] = [re.sub(r";\s*(verified|unverified)\)", ")", b) for b in job["bullets"]]
    yrs = int(claims.years_in_record(rec, today))
    skills = prof.skills()
    mh = must_haves(posting, prof)
    skills.sort(key=lambda s: 0 if s.lower() in mh else 1)
    summary = rec.summary.strip()
    if not summary:
        bits = [rec.field_plain or headline]
        if yrs >= 1:
            bits.append(f"{yrs}+ years across {', '.join(dict.fromkeys(t for t in rec.titles_held[:3]))}")
        if skills:
            bits.append("Tools and skills: " + ", ".join(skills[:5]))
        summary = ". ".join(b for b in bits if b) + "."
    certs = [c for c in rec.certs if c.get("name") and not expired(c, today) and "leave off" not in str(c.get("status", "")).lower()]
    return {"headline": headline, "summary": summary, "jobs": jobs, "education": rec.education, "certs": certs,
            "skills": skills, "languages": rec.languages, "must_haves": mh}


CSS = """
  @page { size: auto; margin: 0.55in 0.6in; }
  body { font-family: Arial, Helvetica, sans-serif; font-size: 10.5pt; line-height: 1.35; color: #1a1a1a; margin: 0; }
  h1 { font-size: 20pt; letter-spacing: 0.3pt; margin: 0; color: #12324f; }
  .headline { font-size: 11.5pt; color: #12324f; margin: 1pt 0 2pt 0; }
  .contact { font-size: 9.5pt; color: #333; margin: 0 0 6pt 0; }
  h2 { font-size: 10.5pt; text-transform: uppercase; letter-spacing: 1pt; color: #12324f; border-bottom: 1.2pt solid #12324f;
       margin: 11pt 0 4pt 0; padding-bottom: 1.5pt; }
  h3 { font-size: 10.5pt; margin: 7pt 0 0 0; }
  .meta { color: #444; font-size: 9.5pt; margin: 0 0 2pt 0; }
  p { margin: 0 0 3pt 0; }
  ul { margin: 2pt 0 3pt 15pt; padding: 0; }
  li { margin: 0 0 1.5pt 0; }
"""


def e(s) -> str:
    return html.escape(str(s or ""))


def resume_html(prof: Profile, plan: dict) -> str:
    c = prof.contact()
    name = prof.name or prof.record.name
    contact = " | ".join(x for x in [c.get("city"), c.get("phone"), c.get("email")] + list(c.get("links") or []) if x)
    out = [f"<!DOCTYPE html>\n<html lang=\"en\">\n<head>\n<meta charset=\"utf-8\">\n<title>{e(name)} Resume</title>\n<style>{CSS}</style>\n</head>\n<body>",
           f"<h1>{e(name)}</h1>", f"<p class=\"headline\">{e(plan['headline'])}</p>", f"<p class=\"contact\">{e(contact)}</p>",
           "<h2>Summary</h2>", f"<p>{e(plan['summary'])}</p>", "<h2>Experience</h2>"]
    for j in plan["jobs"]:
        out.append(f"<h3>{e(j['title'])}, {e(j['employer'])}</h3>")
        out.append(f"<p class=\"meta\">{e(j['city'])}{' | ' if j['city'] else ''}{e(j['start'])} to {e(j['end'])}</p>")
        if j["bullets"]:
            out.append("<ul>" + "".join(f"<li>{e(b)}</li>" for b in j["bullets"]) + "</ul>")
    if plan["education"]:
        out.append("<h2>Education</h2>")
        for ed in plan["education"]:
            cred = ", ".join(x for x in [ed.get("credential"), ed.get("field")] if x)
            dates = ed.get("dates") or ""
            end = mon_yyyy(dates.split(" to ")[-1]) if dates else ""
            out.append(f"<p><strong>{e(cred)}</strong>, {e(re.sub(r' *[(]fictional[)]', '', ed.get('school', '')))}"
                       f"{', ' + e(ed.get('city')) if ed.get('city') else ''}{' | ' + e(end) if end else ''}</p>")
    if plan["certs"]:
        out.append("<h2>Certifications and Licences</h2><ul>")
        for ct in plan["certs"]:
            bits = [ct.get("name"), ct.get("issuer")]
            earned = mon_yyyy(ct.get("earned", "")) if ct.get("earned") and ct.get("earned") != "n/a" else ""
            exp = mon_yyyy(ct.get("expires", "")) if re.match(r"\d", str(ct.get("expires", ""))) else ""
            line = ", ".join(e(re.sub(r" *[(]fictional[)]", "", b)) for b in bits if b)
            if earned:
                line += f" | {e(earned)}"
            if exp:
                line += f", expires {e(exp)}"
            out.append(f"<li>{line}</li>")
        out.append("</ul>")
    if plan["skills"]:
        out.append("<h2>Skills</h2>")
        out.append(f"<p>{e(', '.join(plan['skills']))}</p>")
    if plan["languages"]:
        out.append("<h2>Languages</h2>")
        out.append("<p>" + e(", ".join(f"{l.get('language')} ({l.get('level')})" for l in plan["languages"] if l.get("language"))) + "</p>")
    out.append("</body>\n</html>\n")
    return "\n".join(out)


def cover_text(prof: Profile, plan: dict, job: dict, research_line: str = "") -> str:
    ow = (prof.answers.get("own_words") or {})
    why = ow.get("why_this_work") or ow.get("why") or ""
    c = prof.contact()
    name = prof.name or prof.record.name
    proofs = []
    for j in plan["jobs"]:
        for b in j["bullets"][:2]:
            proofs.append((j, b))
    proofs = proofs[:2]
    body = [f"Dear {job.get('contact') or 'Hiring Team'},", ""]
    opening = f"I am applying for the {job.get('title')} role at {job.get('company')}."
    if why:
        opening += f" {why.strip()}"
    body += [opening, ""]
    if proofs:
        groups: dict[tuple, list[str]] = {}
        for j, b in proofs:
            groups.setdefault((j["title"], j["employer"]), []).append(b)
        for (title, employer), bs in groups.items():
            body.append(f"From my work as {title} at {employer}:")
            body += [f"- {b}" for b in bs]
            body.append("")
    if research_line:
        body += [research_line, ""]
    start = (prof.answers.get("schedule") or {}).get("earliest_start")
    close = "I would welcome a conversation about the role."
    if start:
        close = f"I can start {start}. " + close
    body += [close, "", "Sincerely,", name]
    head = [name, " · ".join(x for x in [c.get("city"), c.get("email"), c.get("phone")] if x), "", date.today().strftime("%B %d, %Y"),
            "", str(job.get("company") or ""), f"Re: {job.get('title')}", ""]
    return "\n".join(head + body) + "\n"


def cover_html(text: str, name: str) -> str:
    paras = "".join(f"<p>{e(p)}</p>" if p.strip() else "" for p in text.split("\n"))
    return (f"<!DOCTYPE html>\n<html lang=\"en\"><head><meta charset=\"utf-8\"><title>{e(name)} Cover Letter</title>"
            f"<style>{CSS} p {{ margin: 0 0 6pt 0; }}</style></head><body>{paras}</body></html>\n")


def safe(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "-", s or "").strip("-")[:40] or "x"


def tailor(prof: Profile, job: dict, out_dir: Path, research_line: str = "", today: date | None = None,
           pack_keywords: list[str] | None = None, make_pdf: bool = True) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    posting = f"{job.get('title', '')}\n{job.get('company', '')}\n{job.get('description', '')}"
    (out_dir / "posting.txt").write_text(posting, encoding="utf-8")
    plan = plan_resume(prof, posting, today=today)
    if pack_keywords:
        plan["must_haves"] = must_haves(posting, prof, pack_keywords)
    rhtml = resume_html(prof, plan)
    rpath = out_dir / "resume.html"
    rpath.write_text(rhtml, encoding="utf-8")
    ctext = cover_text(prof, plan, job, research_line)
    (out_dir / "cover.md").write_text(ctext, encoding="utf-8")
    name = prof.name or prof.record.name
    (out_dir / "cover.html").write_text(cover_html(ctext, name), encoding="utf-8")

    # claims: every resume line traces to the record
    lines = [plan["headline"], plan["summary"]] + [b for j in plan["jobs"] for b in j["bullets"]]
    table = claims.claims_table(lines, prof.record)
    from . import yamlite as _y
    said = _y.dump(prof.answers) if prof.answers else ""
    c0 = prof.contact()
    contact_txt = " ".join(str(v) for v in c0.values())
    resume_txt = ats.visible_text(rhtml).replace(contact_txt, " ")
    for v in c0.values():
        resume_txt = resume_txt.replace(str(v), " ") if isinstance(v, str) else resume_txt
    resume_txt = re.sub(r"\b(?:%s) \d{4}\b" % "|".join(MONTHS), " ", resume_txt)
    findings = claims.check(resume_txt, prof.record, prof.facts, posting=posting, target_company=job.get("company", ""),
                            headline=plan["headline"], today=today, extra_text=said)
    cover_body = ctext.split("Dear", 1)[-1]
    cover_findings = claims.check(cover_body, prof.record, prof.facts, posting=posting, target_company=job.get("company", ""),
                                  cited=bool(research_line), today=today, extra_text=said)
    # the cover may name the employer and role; those are not claims about the person
    cover_findings = [f for f in cover_findings if not (f.rule == "posting_only" and f.match in claims.tokens(f"{job.get('title')} {job.get('company')}"))]
    errors = [f for f in findings + cover_findings if f.severity == "error"] + [r for r in table if r["verdict"] != "ok"]
    words = len(re.findall(r"\b\w+\b", ctext.split("Dear", 1)[-1]))

    md = ["# Claims table", "", f"Role: {job.get('title')} at {job.get('company')}", "",
          "| Resume line | Record source | Verdict |", "|---|---|---|"]
    for r in table:
        md.append(f"| {r['line'].replace('|', '/')} | {r['source'].replace('|', '/')[:120]} | {r['verdict']} |")
    md += ["", "## Claims check", ""]
    allf = [("resume", f) for f in findings] + [("cover", f) for f in cover_findings]
    md += [f"- {where}: {f.severity} {f.rule}: `{f.match}` ({f.message})" for where, f in allf] or ["- no findings"]
    md += ["", f"Must-haves found in the posting and backed by the record: {', '.join(plan['must_haves']) or 'none'}"]
    (out_dir / "claims.md").write_text("\n".join(md) + "\n", encoding="utf-8")

    pdf = out_dir / "resume.pdf"
    pdf_ok, pdf_note = (False, "PDF skipped")
    if make_pdf:
        pdf_ok, pdf_note = html_to_pdf(rpath, pdf)
        html_to_pdf(out_dir / "cover.html", out_dir / "cover.pdf")
    c = prof.contact()
    expect = [x for x in [name, c.get("phone"), c.get("email")] if x]  # same order as the contact line
    for j in plan["jobs"]:
        expect += [j["title"], j["employer"]]
    posting_terms = [t for t in must_haves(posting, prof, pack_keywords or []) if t]
    gate = ats.gate(rpath, pdf if pdf_ok else None, expect, posting_terms or None)
    if not pdf_ok:
        gate.setdefault("parse", {"ok": None, "note": pdf_note})
    (out_dir / "ats.txt").write_text(ats.report(gate) + "\n", encoding="utf-8")
    first, last = (name.split(" ", 1) + [""])[:2]
    final_names = {"resume": f"{safe(first)}-{safe(last)}-Resume-{safe(job.get('company'))}.pdf",
                   "cover": f"{safe(first)}-{safe(last)}-Cover-{safe(job.get('company'))}.pdf"}
    if pdf_ok:
        shutil.copy(pdf, out_dir / final_names["resume"])
        if (out_dir / "cover.pdf").is_file():
            shutil.copy(out_dir / "cover.pdf", out_dir / final_names["cover"])
    result = {"job": {k: job.get(k) for k in ("id", "company", "title", "url", "apply_url", "ats", "dedupe_key")},
              "ready": not errors and gate["pass"], "claims_errors": len(errors), "ats_pass": gate["pass"],
              "ats_score": (gate.get("structure") or {}).get("score"), "pdf": pdf_ok, "pdf_note": pdf_note,
              "cover_words": words, "keywords": gate.get("keywords"), "files": final_names if pdf_ok else {},
              "dir": str(out_dir)}
    (out_dir / "pack.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    return result
