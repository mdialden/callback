"""Every way to apply, not just online forms (playbook 08): apply sheet (copy-paste blocks), email draft,
phone-call script, walk-in kit, paper-form prep, agency or union registration.

All text comes from answers.yaml (and record facts passed in). A missing fact shows as [Needs you: ...];
nothing is invented. Callback drafts; the person sends, calls, signs and hands in.

    paths = write_kit(answers, job, out_dir, guidance="step_by_step")
"""
from __future__ import annotations

import mimetypes
import re
from email.message import EmailMessage
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from .. import answers as bank

ROUTES = ("online", "email", "phone", "walk_in", "paper", "agency")
HINTS = [
    ("email", r"\b(e-?mail (your )?(resume|cv|application)|send (your )?(resume|cv) to|apply by e-?mail)\b"),
    ("walk_in", r"\b(apply in person|walk-?ins? welcome|drop (off|by) (your )?(resume|cv)|hiring event|job fair|open interviews?)\b"),
    ("phone", r"\b(call (us|the store|our office)|phone (us|to apply)|apply by phone|text .* to apply)\b"),
    ("paper", r"\b(paper application|application form .* (pick up|download|print)|print(ed)? (application|form)|mail (your )?application)\b"),
    ("agency", r"\b(register with (our|the) agency|union hall|dispatch list|staffing agency)\b"),
]
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
MISSING = "[Needs you: {}]"

WEAR = {
    "trades": "Clean work clothes and safety boots; bring your own PPE if you have it.",
    "construction": "Clean work clothes and safety boots; bring your own PPE if you have it.",
    "warehouse": "Clean work clothes and closed-toe shoes or safety boots.",
    "healthcare": "Clean business casual, closed-toe shoes, hair tied back.",
    "retail": "Neat and clean, a step up from what the staff wear.",
    "hospitality": "Neat and clean, a step up from what the staff wear; closed-toe non-slip shoes for kitchen roles.",
    "office": "Business casual.",
    "public sector": "Business casual.",
    "education": "Business casual.",
}


def pick_route(item: dict) -> str:
    r = str(item.get("route") or "").strip().lower().replace("-", "_").replace(" ", "_")
    if r in ROUTES:
        return r
    url = str(item.get("apply_url") or item.get("apply_route") or item.get("url") or "")
    if url.startswith("mailto:"):
        return "email"
    if url.startswith("tel:"):
        return "phone"
    if url.startswith(("http://", "https://")) and not re.search(r"\.pdf($|\?)", url, re.I):
        return "online"
    text = f"{item.get('how_to_apply') or ''} {item.get('description') or ''}"
    for route, pat in HINTS:
        if re.search(pat, text, re.I):
            return route
    if re.search(r"\.pdf($|\?)", url, re.I):
        return "paper"
    return "online" if url else "email" if EMAIL_RE.search(text) else "phone"


def _a(answers: dict, label: str, ctx: dict) -> str:
    r = bank.answer(label, answers, ctx)
    return str(r["value"]) if r["status"] == "answered" and r["value"] not in (None, "") else ""


def _v(x, what: str) -> str:
    return str(x) if x not in (None, "", [], {}) else MISSING.format(what)


def _yes(v) -> bool | None:
    if isinstance(v, bool):
        return v
    t = str(v or "").strip().lower()
    return True if t in ("yes", "y", "true") else False if t in ("no", "n", "false") else None


def _ctx(job: dict) -> dict:
    return {"country": job.get("country"), "company": job.get("company"), "source_label": job.get("source_label"),
            "pay_range": job.get("pay_range")}


def _name(answers: dict) -> str:
    i = answers.get("identity") or {}
    return i.get("preferred_name") or i.get("legal_name") or ""


def _address(answers: dict, job: dict) -> dict:
    addrs = [a for a in (answers.get("identity") or {}).get("addresses") or [] if isinstance(a, dict)]
    cc = str(job.get("country") or "").upper()
    for a in addrs:
        if cc and str(a.get("country") or "").upper() == cc:
            return a
    return addrs[0] if addrs else {}


def _block(title: str, rows: list[tuple[str, str]]) -> list[str]:
    out = [f"### {title}", "```"]
    out += [f"{k}: {v}" for k, v in rows]
    return out + ["```", ""]


STANDARD_Q = [
    ("Eligibility", ["Are you legally authorized to work in the country where this job is located?",
                     "Will you now or in the future require sponsorship for employment visa status?",
                     "Are you at least 18 years of age?", "Are you willing to undergo a background check?",
                     "Do you have a valid driver's licence?", "Are you willing to relocate?"]),
    ("Pay and start", ["Desired salary", "When can you start?", "Notice period"]),
    ("Other", ["How did you hear about this job?", "Have you previously worked for this company?"]),
]


def standard_answers(answers: dict, job: dict) -> tuple[list[tuple[str, list[tuple[str, str]]]], list[str]]:
    """Sections of (question, answer) from the bank, plus the questions the bank cannot answer."""
    ctx = _ctx(job)
    i = answers.get("identity") or {}
    a = _address(answers, job)
    links = i.get("links") or {}
    sections = [("Contact", [("Legal name", _v(i.get("legal_name"), "legal name")),
                             ("Preferred name", i.get("preferred_name") or i.get("legal_name") or MISSING.format("name")),
                             ("Email", _v(i.get("email"), "email")), ("Phone", _v(i.get("phone"), "phone"))]
                 + [(k.title(), str(v)) for k, v in (links.items() if isinstance(links, dict) else []) if v]),
                ("Address", [("Street", _v(" ".join(x for x in [str(a.get("unit") or ""), str(a.get("street") or "")] if x).strip(), "street")),
                             ("City", _v(a.get("city"), "city")), ("County", a.get("county") or "-"),
                             ("State/Province", _v(a.get("region"), "region")), ("Postal/ZIP", _v(a.get("postal"), "postal code")),
                             ("Country", _v(a.get("country"), "country"))])]
    needs = []
    for title, qs in STANDARD_Q:
        rows = []
        for q in qs:
            v = _a(answers, q, ctx)
            if not v:
                needs.append(q)
            rows.append((q, v or MISSING.format("answer once, it is saved")))
        sections.append((title, rows))
    return sections, needs


def history_rows(answers: dict) -> list[tuple[str, list[tuple[str, str]]]]:
    out = []
    for h in answers.get("history") or []:
        if not isinstance(h, dict) or not h.get("employer"):
            continue
        out.append((f"{h.get('employer')} ({h.get('start') or '?'} to {h.get('end') or '?'})", [
            ("Employer", str(h.get("employer"))), ("Job title", _v(h.get("title"), "title")),
            ("Street", _v(h.get("street"), "employer street address")), ("City", _v(h.get("city"), "city")),
            ("Postal/ZIP", _v(h.get("postal"), "employer postal code")),
            ("Start (MM/YYYY)", _v(h.get("start"), "start month")), ("End (MM/YYYY)", _v(h.get("end"), "end month")),
            ("Supervisor", _v(h.get("supervisor_name"), "supervisor name")),
            ("Supervisor phone/email", _v(h.get("supervisor_contact"), "supervisor contact")),
            ("May we contact", _v(h.get("may_contact"), "may we contact")),
            ("Reason for leaving", _v(h.get("reason_for_leaving"), "reason for leaving"))]))
    return out


def education_rows(answers: dict) -> list[tuple[str, list[tuple[str, str]]]]:
    out = []
    for e in answers.get("education") or []:
        if isinstance(e, dict) and e.get("school"):
            out.append((str(e["school"]), [("School", str(e["school"])), ("City", _v(e.get("city"), "school city")),
                                            ("Credential", _v(e.get("credential"), "credential")), ("Field", e.get("field") or "-"),
                                            ("Start", _v(e.get("start"), "start")), ("Finish", _v(e.get("finish"), "finish"))]))
    return out


def reference_rows(answers: dict) -> list[tuple[str, list[tuple[str, str]]]]:
    out = []
    for r in answers.get("references") or []:
        if isinstance(r, dict) and r.get("name") and _yes(r.get("agreed_to_contact")) is not False:
            out.append((str(r["name"]), [("Name", str(r["name"])), ("Title", r.get("title") or "-"),
                                         ("Workplace", r.get("workplace") or "-"), ("Relationship", r.get("relationship") or "-"),
                                         ("Phone", _v(r.get("phone"), "reference phone")), ("Email", r.get("email") or "-")]))
    return out


def certs(answers: dict) -> list[str]:
    out = []
    for c in ((answers.get("training") or {}).get("certifications") or []):
        if isinstance(c, dict) and c.get("name"):
            bits = [str(c["name"])] + [f"{k} {c[k]}" for k in ("number", "expires") if c.get(k)]
            out.append(", ".join(bits))
    dl = (answers.get("eligibility") or {}).get("drivers_licence") or {}
    if isinstance(dl, dict) and _yes(dl.get("has")):
        out.append("Driver's licence" + (f", class {dl['class']}" if dl.get("class") else ""))
    return out


def _howto(guidance: str, steps: list[str]) -> list[str]:
    if guidance != "step_by_step":
        return []
    return ["## How to use this", ""] + [f"{n}. {s}" for n, s in enumerate(steps, 1)] + [""]


def apply_sheet(answers: dict, job: dict, plan: list[dict] | None = None, files: dict | None = None,
                guidance: str = "some_help", route: str | None = None) -> str:
    """Copy-paste blocks: needs-you items first, then every answer (in the live form's order when a plan exists)."""
    files = files or {}
    route = route or pick_route(job)
    head = [f"# Apply sheet: {job.get('title') or 'Role'} at {job.get('company') or 'Employer'}", "",
            f"- Link: {job.get('apply_url') or job.get('url') or '-'}", f"- Route: {route.replace('_', ' ')}",
            f"- Resume: {files.get('resume') or '-'}", f"- Cover letter: {files.get('cover') or '-'}", ""]
    if route == "online":
        steps = ["Open the link in your usual browser.", "Do the items under 'Needs you' first.",
                 "Copy each answer from its box into the form field with the same name.",
                 "Tick consent boxes yourself only if you agree.", "Check every page, then press Submit yourself."]
    else:
        steps = [f"Use the {route.replace('_', '-')} file next to this sheet for how to apply.",
                 "Do the items under 'Needs you' first.",
                 "If you get a form, copy each answer from its box into the field with the same name.",
                 "Tick consent boxes yourself only if you agree."]
    head += _howto(guidance, steps)
    sections, needs = standard_answers(answers, job)
    body: list[str] = []
    never: list[str] = []
    if plan:
        needs = [f"{p.get('label') or p.get('name')}: {p.get('why')}" for p in plan if p["action"] == "leave" and p.get("why") != "already filled"]
        never = [str(p.get("label") or "")[:120] for p in plan if p["action"] == "never"]
        rows = [(str(p.get("label") or p.get("name") or "")[:120], str(p.get("value"))) for p in plan if p["action"] == "fill"]
        body += _block("Answers in form order", rows)
    else:
        for title, rows in sections:
            body += _block(title, rows)
    for title, rows in history_rows(answers):
        body += _block(f"Work history: {title}", rows)
    for title, rows in education_rows(answers):
        body += _block(f"Education: {title}", rows)
    for title, rows in reference_rows(answers):
        body += _block(f"Reference: {title}", rows)
    own = answers.get("own_words") or {}
    for k, v in own.items() if isinstance(own, dict) else []:
        if v:
            body += _block(f"Your words: {k.replace('_', ' ')}", [("Text", str(v))])
    out = head + ["## Needs you", ""] + ([f"- {n}" for n in needs] or ["- Nothing: every standard answer is in your bank."]) + [""]
    out += ["## Tick yourself (never pre-ticked)", "", "- Privacy, terms, consent, certification and signature boxes: read them, tick only if you agree."]
    out += [f"- {n}" for n in never] + ["- Marketing, text-message and talent-pool opt-ins: leave unticked.", ""]
    out += ["## Answers", ""] + body
    return "\n".join(out).rstrip() + "\n"


def _mailto(job: dict) -> tuple[str, str]:
    url = str(job.get("apply_url") or job.get("url") or "")
    if url.startswith("mailto:"):
        u = urlparse(url)
        q = parse_qs(u.query)
        return unquote(u.path), unquote((q.get("subject") or [""])[0])
    m = EMAIL_RE.search(f"{job.get('apply_email') or ''} {job.get('how_to_apply') or ''} {job.get('description') or ''}")
    return (m.group(0) if m else ""), ""


def email_draft(answers: dict, job: dict, cover_text: str | None = None, files: dict | None = None) -> dict:
    files = files or {}
    to, subj = _mailto(job)
    ref = job.get("ref") or job.get("reference")
    subject = subj or f"Application: {job.get('title') or 'open position'}" + (f" (Ref {ref})" if ref else "") + (f" - {_name(answers)}" if _name(answers) else "")
    i = answers.get("identity") or {}
    start = (answers.get("schedule") or {}).get("earliest_start")
    greet = f"Hello {job['contact']}," if job.get("contact") else "Hello,"
    attach = [p for p in (files.get("resume"), files.get("cover")) if p and Path(p).is_file()]
    if cover_text:
        main = cover_text.strip()
    else:
        main = (f"I am applying for the {job.get('title') or 'open'} position{f' (reference {ref})' if ref else ''} at "
                f"{job.get('company') or 'your company'}. My resume is attached"
                + (" with a cover letter." if files.get("cover") else ".")
                + (f"\n\nI can start {start}." if start else ""))
    sign = "\n".join(x for x in [_name(answers), i.get("phone"), i.get("email")] if x)
    body = f"{greet}\n\n{main}\n\nThank you for your time.\n\n{sign}\n"
    return {"to": to or MISSING.format("the email address from the posting"), "subject": subject, "body": body, "attachments": attach}


def email_eml(draft: dict, sender: str = "") -> bytes:
    """A draft .eml the person opens in their mail app, checks and sends. Never sent by Callback."""
    m = EmailMessage()
    m["To"] = draft["to"]
    if sender:
        m["From"] = sender
    m["Subject"] = draft["subject"]
    m["X-Unsent"] = "1"  # opens as a draft in Outlook and Apple Mail
    m.set_content(draft["body"])
    for p in draft.get("attachments") or []:
        path = Path(p)
        ctype = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        main, sub = ctype.split("/", 1)
        m.add_attachment(path.read_bytes(), maintype=main, subtype=sub, filename=path.name)
    return bytes(m)


def _intro(answers: dict, job: dict, in_person: bool = False) -> str:
    name = _name(answers) or MISSING.format("your name")
    hist = [h for h in answers.get("history") or [] if isinstance(h, dict) and h.get("title")]
    line = f"Hi, my name is {name}. I'm {'here' if in_person else 'calling'} about the {job.get('title') or 'open'} job"
    line += f" I saw on {job['source_label']}." if job.get("source_label") else "."
    if hist:
        h = hist[0]
        now = str(h.get("end") or "").lower() in ("present", "current", "now", "")
        line += f" I {'work' if now else 'worked'} as {h['title']} at {h.get('employer') or 'my last job'}."
    c = certs(answers)
    if c:
        line += f" I have my {c[0].split(',')[0]}."
    start = (answers.get("schedule") or {}).get("earliest_start")
    if start:
        line += f" I can start {start}."
    return line


def availability(answers: dict) -> list[str]:
    av = (answers.get("schedule") or {}).get("availability") or {}
    rows = [f"{d.title()}: {t}" for d, t in av.items() if t] if isinstance(av, dict) else []
    return rows or [MISSING.format("the days and times you can work")]


def phone_script(answers: dict, job: dict, guidance: str = "some_help") -> str:
    who = job.get("contact") or "the hiring manager, or whoever does hiring"
    out = [f"# Call script: {job.get('title') or 'Role'} at {job.get('company') or 'Employer'}", "",
           f"- Number: {job.get('phone') or MISSING.format('the phone number from the posting')}",
           f"- Ask for: {who}", ""]
    out += _howto(guidance, ["Call on a weekday, mid-morning or mid-afternoon, away from busy hours.",
                             "Read the intro slowly; it is about 20 seconds.", "Ask the two questions.",
                             "Write down the name of the person you spoke to and what happens next."])
    out += ["## Intro (about 20 seconds)", "", "```", _intro(answers, job), "```", "",
            "## Ask", "", "1. Is the position still open?", "2. What is the best way to apply: online, by email, or in person?",
            "3. Who should I follow up with, and when?", "",
            "## If they ask you to come in", "", "Your availability:", ""] + [f"- {a}" for a in availability(answers)] + [
            "", "## If they ask about pay", "", f"- {(_a(answers, 'Desired salary', _ctx(job)) or MISSING.format('your pay target'))}", "",
            "## Write down", "", "- Spoke to:", "- Date and time:", "- Next step:", ""]
    return "\n".join(out)


def walk_in_kit(answers: dict, job: dict, field: str | None = None, guidance: str = "some_help") -> str:
    f = (field or job.get("field") or job.get("family") or "").lower()
    wear = next((v for k, v in WEAR.items() if k in f), "Neat and clean, a step up from what the staff wear.")
    el = answers.get("eligibility") or {}
    bring = ["2-3 printed copies of your resume", "Photo ID"]
    bring += [f"Proof of: {c}" for c in certs(answers)]
    if reference_rows(answers):
        bring.append("Your reference list (names and phone numbers, printed)")
    auths = el.get("work_authorization") or []
    if any(isinstance(a, dict) and re.search(r"permit|visa|work", str(a.get("status") or ""), re.I) for a in auths):
        bring.append("Your work permit")
    bring += ["Your availability written down (below)", "A pen"]
    out = [f"# Walk-in kit: {job.get('title') or 'Role'} at {job.get('company') or 'Employer'}", "",
           f"- Where: {job.get('address') or job.get('location') or MISSING.format('the address')}",
           f"- Best time: {job.get('best_time') or 'a weekday mid-afternoon (2 to 4 pm), away from rush times'}",
           f"- Ask for: {job.get('contact') or 'the manager or the person who does hiring'}", f"- Wear: {wear}", ""]
    out += _howto(guidance, ["Pack everything on the list the night before.", "Go at the best time and ask for the manager.",
                             "Say the intro, hand over your resume, and ask the two questions.",
                             "If they hand you a form, use your apply sheet to copy the answers.",
                             "Write down who you spoke to; follow up in 3 to 5 days."])
    out += ["## Bring", ""] + [f"- [ ] {b}" for b in bring] + ["", "## Intro (about 20 seconds)", "", "```", _intro(answers, job, in_person=True), "```", "",
            "## Ask", "", "1. Are you hiring for this role now?", "2. Can I leave my resume with you, or apply another way?", "",
            "## Availability", ""] + [f"- {a}" for a in availability(answers)] + [
            "", "## Write down", "", "- Spoke to:", "- Date:", "- Next step:", ""]
    return "\n".join(out)


def paper_form_prep(answers: dict, job: dict, guidance: str = "some_help") -> str:
    out = [f"# Paper form prep: {job.get('title') or 'Role'} at {job.get('company') or 'Employer'}", "",
           "Copy these by hand in the form's order. Block capitals, black pen. Dates as MM/YYYY unless the form says otherwise.", ""]
    out += _howto(guidance, ["Read the whole form once before writing.", "Fill each box from the matching block below.",
                             "Leave a box blank rather than guess; ask if unsure.",
                             "Read any declaration before you sign; signing and dating is yours.", "Attach or staple your resume if they allow it."])
    sections, needs = standard_answers(answers, job)
    for title, rows in sections:
        out += _block(title, rows)
    for title, rows in history_rows(answers):
        out += _block(f"Work history: {title}", rows)
    for title, rows in education_rows(answers):
        out += _block(f"Education: {title}", rows)
    for title, rows in reference_rows(answers):
        out += _block(f"Reference: {title}", rows)
    c = certs(answers)
    if c:
        out += _block("Licences and certificates", [(str(n + 1), x) for n, x in enumerate(c)])
    out += ["## Before you write", ""] + ([f"- Decide: {n}" for n in needs] or ["- Nothing missing."]) + [
        "- Signature and date: yours, after you read the declaration.", ""]
    return "\n".join(out)


def agency_checklist(answers: dict, job: dict, guidance: str = "some_help") -> str:
    out = [f"# Agency or union registration: {job.get('company') or 'Agency'}", ""]
    out += _howto(guidance, ["Call or visit to book a registration time.", "Bring everything on the list.",
                             "Tell them the work you want and your availability.", "Ask how they share new jobs and how often to check in."])
    out += ["## Bring", "", "- [ ] Resume (printed and as a file)", "- [ ] Photo ID and proof you may work here (they will ask)"]
    out += [f"- [ ] {c}" for c in certs(answers)]
    out += ["- [ ] Reference list", "- [ ] Bank details for pay (only once you are placed)", "",
            "## Your availability", ""] + [f"- {a}" for a in availability(answers)] + [""]
    return "\n".join(out)


def write_kit(answers: dict, job: dict, out_dir: Path, route: str | None = None, plan: list[dict] | None = None,
              files: dict | None = None, cover_text: str | None = None, guidance: str = "some_help") -> list[Path]:
    """Write the apply sheet plus the route's own file into out_dir. Returns the paths written."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    route = route or pick_route(job)
    written = []
    p = out_dir / "apply-sheet.md"
    p.write_text(apply_sheet(answers, job, plan, files, guidance, route), encoding="utf-8")
    written.append(p)
    if route == "email":
        d = email_draft(answers, job, cover_text, files)
        md = out_dir / "email-draft.md"
        md.write_text(f"To: {d['to']}\nSubject: {d['subject']}\nAttach: {', '.join(Path(a).name for a in d['attachments']) or '-'}\n\n{d['body']}",
                      encoding="utf-8")
        written.append(md)
        if EMAIL_RE.fullmatch(d["to"] or ""):
            eml = out_dir / "email-draft.eml"
            eml.write_bytes(email_eml(d, (answers.get("identity") or {}).get("email") or ""))
            written.append(eml)
    elif route == "phone":
        written.append(_w(out_dir / "call-script.md", phone_script(answers, job, guidance)))
    elif route == "walk_in":
        written.append(_w(out_dir / "walk-in-kit.md", walk_in_kit(answers, job, guidance=guidance)))
    elif route == "paper":
        written.append(_w(out_dir / "paper-form.md", paper_form_prep(answers, job, guidance)))
    elif route == "agency":
        written.append(_w(out_dir / "agency.md", agency_checklist(answers, job, guidance)))
    return written


def _w(p: Path, text: str) -> Path:
    p.write_text(text, encoding="utf-8")
    return p
