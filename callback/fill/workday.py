"""Workday, page by page. Workday applications are a fixed run of pages:

    (start) -> Sign In / Create Account -> My Information -> My Experience -> Application Questions
            -> Voluntary Disclosures -> (Self Identify) -> Review

Callback:
- opens the posting's `/apply/applyManually` link (the "Apply Manually" button starts with "Apply", which the
  guard never presses);
- on Sign In / Create Account fills email and a stored password only with the person's account consent
  (accounts.py). Pressing Create Account or Sign In is always the person's click;
- on each form page fills from the answer bank (and the live-answer pass when the caller passes it), then on
  My Experience adds work history and education rows from me/record.md (the repeaters);
- presses Save and Continue only through guard.check_nav, and stops when a required field is still empty, when
  Workday shows an error, or on a consent box (Voluntary Disclosures terms are the person's);
- stops on Review. Never Submit there: the guard refuses it, and this module never looks for that button.

    res = drive(tab, item, answers, rec, store=None, live_pass=None)   -> {verdict, reasons, notes, pages, step}
"""
from __future__ import annotations

import json
import re
import time

from . import accounts, forms, guard

STEPS = ("start", "sign_in", "my_information", "my_experience", "application_questions", "voluntary_disclosures",
         "self_identify", "review")
STEP_WORDS = [("review", r"^review$"), ("self_identify", r"self[- ]identify"), ("voluntary_disclosures", r"voluntary disclosures?"),
              ("application_questions", r"application questions|questionnaire"), ("my_experience", r"my experience"),
              ("my_information", r"my information")]
NEXT_RE = re.compile(r"^(save and continue|next|continue)$", re.I)
MONTHS = "jan feb mar apr may jun jul aug sep oct nov dec".split()

STATE_JS = r"""
(() => {
  const clean = (t) => (t || '').replace(/\s+/g, ' ').trim();
  const vis = (el) => { const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  const q = (s) => Array.from(document.querySelectorAll(s)).filter(vis);
  const active = q('[data-automation-id=progressBarActiveStep], [aria-current=step]').map((e) => clean(e.innerText));
  const heads = q('h2, h3, [data-automation-id=pageHeader]').map((e) => clean(e.innerText)).slice(0, 6);
  const signin = q('[data-automation-id=signInContent], [data-automation-id=createAccountContent], [data-automation-id=signInLink], [data-automation-id=createAccountLink]').length > 0
    || (q('input[type=password]').length > 0 && /sign in|create account/i.test(document.body.innerText.slice(0, 3000)));
  const start = q('[data-automation-id=applyManually], [data-automation-id=autofillWithResume]').length > 0;
  const errors = q('[data-automation-id=errorMessage], [data-automation-id=errorBanner], [role=alert]').map((e) => clean(e.innerText)).filter(Boolean).slice(0, 8);
  const buttons = q('button, [role=button]').map((b) => clean(b.innerText || b.getAttribute('aria-label'))).filter(Boolean).slice(0, 40);
  return {url: location.href, active, heads, signin, start, errors, buttons, text: clean(document.body.innerText).slice(0, 3000)};
})()
"""

# Repeater helpers: count rows, press a section's Add button, tag a row's fields (ids end in --jobTitle etc.).
REPEAT_JS = r"""
globalThis.__cbwd = {
  rows: (prefix, suffix) => Array.from(document.querySelectorAll(`[id^="${prefix}-"][id$="--${suffix}"]`)).map((e) => e.id.replace(`--${suffix}`, '')),
  addButton: (headRx) => { const re = new RegExp(headRx, 'i');
    document.querySelectorAll('[data-cbwd-add]').forEach((x) => x.removeAttribute('data-cbwd-add'));
    for (const g of document.querySelectorAll('[role=group], section, fieldset, div[data-automation-id]')) {
      const h = g.querySelector('h3, h4, legend, [data-automation-id*=Heading], [data-automation-id*=heading]');
      if (!h || !re.test((h.innerText || '').trim())) continue;
      const b = Array.from(g.querySelectorAll('button, [role=button]')).find((x) => /^add( another)?$/i.test((x.innerText || x.getAttribute('aria-label') || '').trim()));
      if (b) { b.dataset.cbwdAdd = '1'; return '[data-cbwd-add="1"]'; } }
    return null; },
  val: (sel) => { const el = document.querySelector(sel); if (!el) return null; return el.type === 'checkbox' ? (el.checked ? 'on' : '') : (el.value || el.innerText || '').trim(); },
};
"""


def apply_url(url: str) -> str:
    """The posting's Apply Manually link: Callback opens it instead of pressing a button that starts with 'Apply'."""
    u = (url or "").split("?")[0].rstrip("/")
    if not re.search(r"myworkdayjobs\.com|myworkday\.com", u, re.I) or "/apply" in u:
        return url
    return u + "/apply/applyManually"


def step_of(st: dict) -> str:
    if st.get("signin"):
        return "sign_in"
    names = " | ".join((st.get("active") or []) + (st.get("heads") or [])[:2])
    for key, rx in STEP_WORDS:
        for part in (st.get("active") or []) + (st.get("heads") or [])[:2]:
            if re.search(rx, part.strip(), re.I):
                return key
    if re.search(r"review", names, re.I):
        return "review"
    if st.get("start"):
        return "start"
    return "unknown"


# ------------------------------------------------------------------ the record as Workday rows (pure)

def _mm_yyyy(s: str) -> tuple[str, str] | None:
    s = (s or "").strip().lower()
    if not s or s in ("present", "now", "current"):
        return None
    m = re.match(r"^(\d{1,2})[/-](\d{4})$", s) or re.match(r"^(\d{4})-(\d{1,2})", s)
    if m:
        a, b = m.groups()
        return (f"{int(a):02d}", b) if len(b) == 4 else (f"{int(b):02d}", a)
    m = re.match(r"^([a-z]{3})[a-z]*\.?\s+(\d{4})$", s)
    if m and m.group(1) in MONTHS:
        return f"{MONTHS.index(m.group(1)) + 1:02d}", m.group(2)
    m = re.match(r"^(\d{4})$", s)
    return ("", m.group(1)) if m else None


def experience_rows(rec) -> list[dict]:
    """Work history rows from the verified record, newest first. Description = the record's duties and results."""
    out = []
    for j in rec.jobs:
        desc = " ".join(x.rstrip(".") + "." for x in (j.duties + j.results)
                        if x and not re.search(r"\(.*unverified|estimate until confirmed", x, re.I))
        desc = re.sub(r"\s*\((source|verified)[^)]*\)", "", desc).replace("..", ".")
        out.append({"title": j.title, "company": re.sub(r"\s*\(fictional\)", "", j.employer).strip(), "location": j.city,
                    "current": (j.end or "").strip().lower() in ("present", "now", "current", ""),
                    "start": _mm_yyyy(j.start), "end": _mm_yyyy(j.end), "description": desc[:2000]})
    return out


def education_rows(rec) -> list[dict]:
    out = []
    for e in rec.education:
        dates = str(e.get("dates") or "")
        parts = re.split(r"\s+to\s+|\s*[-–]\s*", dates)
        cred = str(e.get("credential") or "")
        degree, field = (cred.split(",", 1) + [""])[:2]
        out.append({"school": re.sub(r"\s*\(fictional\)", "", str(e.get("school") or "")).strip(), "degree": degree.strip(),
                    "field": field.strip(), "start": _mm_yyyy(parts[0]) if parts and parts[0] else None,
                    "end": _mm_yyyy(parts[-1]) if len(parts) > 1 else None})
    return out


DEGREE_RX = {"ba": r"bachelor|^b\.?a\b", "bs": r"bachelor|^b\.?s", "bsc": r"bachelor|^b\.?sc", "ma": r"master|^m\.?a\b",
             "ms": r"master|^m\.?s", "msc": r"master", "mba": r"mba|master", "phd": r"doctor|ph\.?d",
             "diploma": r"diploma", "certificate": r"certificate", "associate": r"associate", "high school": r"high school|secondary"}


def degree_regex(degree: str) -> str:
    d = degree.strip().lower().replace(".", "")
    for k, rx in DEGREE_RX.items():
        if d == k or d.startswith(k + " ") or k in d:
            return rx
    return "^" + re.escape(degree.strip()) if degree.strip() else r"^$a"


# ------------------------------------------------------------------ acting on a page

def state(tab) -> dict:
    return tab.eval(STATE_JS) or {}


def _type_date(tab, prefix: str, which: str, mm_yyyy, sleep) -> None:
    if not mm_yyyy:
        return
    mm, yyyy = mm_yyyy
    for part, val in (("Month", mm), ("Year", yyyy)):
        if not val:
            continue
        sel = f'[id="{prefix}--{which}-dateSection{part}-input"]'
        if tab.eval("{" + REPEAT_JS + f"__cbwd.val({json.dumps(sel)})" + "}") in (None,):
            continue
        tab.type_into(sel, val)
        sleep(0.1)


def _add_row(tab, head_rx: str, sleep) -> bool:
    sel = tab.eval("{" + REPEAT_JS + f"__cbwd.addButton({json.dumps(head_rx)})" + "}")
    if not sel:
        return False
    d = tab.describe(sel) or {}
    guard.refuse_if_final(d.get("text") or "")
    if not re.match(r"^add( another)?$", (d.get("text") or d.get("aria") or "").strip(), re.I) or not d.get("w"):
        return False
    tab.mouse(d["x"], d["y"])  # an Add button (Workday buttons may carry no type, which reads as submit)
    sleep(1.0)
    return True


def _rows(tab, prefix: str, suffix: str) -> list[str]:
    return tab.eval("{" + REPEAT_JS + f"__cbwd.rows({json.dumps(prefix)}, {json.dumps(suffix)})" + "}") or []


def _set_if_empty(tab, sel: str, value: str) -> str:
    if not value:
        return "skip"
    cur = tab.eval("{" + REPEAT_JS + f"__cbwd.val({json.dumps(sel)})" + "}")
    if cur is None:
        return "missing"
    if cur:
        return "kept"
    return tab.type_into(sel, value)


def fill_experience(tab, rec, sleep=time.sleep) -> dict:
    """Work Experience and Education repeaters on My Experience, from the record. Fills empty boxes only, so a
    resume parser's rows are kept (check them) and a second run adds nothing twice."""
    done, notes = [], []
    jobs = experience_rows(rec)
    for n, j in enumerate(jobs):
        rows = _rows(tab, "workExperience", "jobTitle")
        if len(rows) < n + 1 and not _add_row(tab, r"^work experience", sleep):
            notes.append("could not add a Work Experience row: add the rest yourself")
            break
        rows = _rows(tab, "workExperience", "jobTitle")
        if len(rows) < n + 1:
            notes.append("Work Experience row did not appear: add the rest yourself")
            break
        pre = rows[n]
        for suf, v in (("jobTitle", j["title"]), ("companyName", j["company"]), ("location", j["location"]),
                       ("roleDescription", j["description"])):
            _set_if_empty(tab, f'[id="{pre}--{suf}"]', v)
        if j["current"]:
            sel = f'[id="{pre}--currentlyWorkHere"]'
            if tab.eval("{" + REPEAT_JS + f"__cbwd.val({json.dumps(sel)})" + "}") == "":
                tab.click(sel)
        _type_date(tab, pre, "startDate", j["start"], sleep)
        if not j["current"]:
            _type_date(tab, pre, "endDate", j["end"], sleep)
        done.append(f"work: {j['title']} at {j['company']}")
    for n, e in enumerate(education_rows(rec)):
        rows = _rows(tab, "education", "schoolName") or _rows(tab, "education", "school")
        if len(rows) < n + 1 and not _add_row(tab, r"^education", sleep):
            notes.append("could not add an Education row: add it yourself")
            break
        rows = _rows(tab, "education", "schoolName") or _rows(tab, "education", "school")
        if len(rows) < n + 1:
            break
        pre = rows[n]
        r = _set_if_empty(tab, f'[id="{pre}--schoolName"]', e["school"])
        if r == "missing":
            notes.append(f"school '{e['school']}' is a search box here: pick it yourself")
        _set_if_empty(tab, f'[id="{pre}--fieldOfStudy"]', e["field"])
        if e["degree"]:
            sel = f'[id="{pre}--degree"]'
            d = tab.describe(sel)
            if d and re.match(r"^(select one|)$", (d.get("text") or "").strip(), re.I):
                if tab.click(sel) == "ok":
                    sleep(0.8)
                    opts = tab.eval(forms.OPTIONS_JS) or []
                    rx = re.compile(degree_regex(e["degree"]), re.I)
                    hit = next((o for o in opts if rx.search(o["text"])), None)
                    if hit:
                        tab.mouse(hit["x"], hit["y"])
                    else:
                        tab.press("Escape")
                        notes.append(f"degree '{e['degree']}' has no matching choice: pick it yourself")
        _type_date(tab, pre, "firstYearAttended", e["start"] and ("", e["start"][1]), sleep)
        _type_date(tab, pre, "lastYearAttended", e["end"] and ("", e["end"][1]), sleep)
        done.append(f"education: {e['school']}")
    return {"done": done, "notes": notes}


def fill_page(tab, item: dict, answers: dict, q: dict, sleep=time.sleep) -> dict:
    """The answer bank on the current page (the same plan the generic filler uses)."""
    from . import engine
    ctx = {"country": item.get("country"), "company": item.get("company")}
    page = engine.read(tab)
    files = {k: v for k, v in (item.get("files") or {}).items() if v}
    plan = forms.plan_fill(page["fields"], answers, ctx, files)
    filled = engine.apply_plan(tab, plan, sleep)
    filled -= engine.read_back(tab, plan)
    return {"filled": filled, "plan": plan, "page": page}


def drive(tab, item: dict, answers: dict, rec, q: dict | None = None, store=None, live_pass=None, max_pages: int = 8,
          sleep=time.sleep, memory=None, filler=None) -> dict:
    """Walk the Workday pages from wherever the tab is, up to Review. Never presses Submit.
    filler: a page.Filler that fills and checks each page (`callback apply`); without it, the older plan and live pass."""
    from . import quirks
    q = q or quirks.for_url(item.get("apply_url") or item.get("url") or "", "workday")
    tab.next_re = NEXT_RE
    notes, filled, pages = [], 0, []
    verdict, reasons = "Needs you", []
    for _ in range(max_pages):
        st = state(tab)
        step = step_of(st)
        pages.append(step)
        if step == "sign_in":
            verdict, reasons, secret = accounts.account_step(tab, item, answers, "workday", store)
            return _res(verdict, reasons, notes, filled, pages, step, secret)
        if step == "review":
            tab.review_seen = True
            if memory is not None:
                memory.mark(tab.target_id)
            errs = st.get("errors") or []
            return _res("Needs you" if errs else "Just Submit", [f"Workday says: {e}" for e in errs], notes, filled, pages, step)
        if step == "start":
            return _res("Needs you", ["Workday start page: choose how to apply yourself (Apply Manually is safest), then run "
                                      f"`fill next {item.get('id')}`"], notes, filled, pages, step)
        if filler is not None:
            if step == "my_experience":
                x = fill_experience(tab, rec, sleep)
                notes += [n for n in x["notes"] if n not in notes]
            if filler.page()["missing"]:
                return _res("Needs you", [], notes, filled, pages, step)
        else:
            r = fill_page(tab, item, answers, q, sleep)
            filled += r["filled"]
        if filler is None and step == "my_experience":
            x = fill_experience(tab, rec, sleep)
            notes += [n for n in x["notes"] if n not in notes]
            if x["done"]:
                notes.append("Workday's resume parser may have added rows too: check My Experience")
            r = fill_page(tab, item, answers, q, sleep)  # rows added above can reveal more fields
        if live_pass is not None:
            try:
                live_pass(tab)
            except Exception as e:  # noqa: BLE001  (live answers never stop the flow)
                notes.append(f"live answers skipped: {str(e)[:80]}")
        from . import tabs
        rows = tabs.dump(tab)
        empty = [x for x in tabs.required_empty(rows) if x.get("kind") != "file"]
        if empty and filler is None:
            consent = [x for x in empty if guard.CONSENT_Q_RE.search(x.get("label") or "")]
            reasons = [f"{(x.get('label') or x.get('kind'))[:80]}: " + ("yours to tick" if x in consent else "still empty")
                       for x in empty]
            return _res("Needs you", reasons + [f"then run `fill next {item.get('id')}` to go on to the next page"],
                        notes, filled, pages, step)
        page = forms_page(tab)
        nxt = next((b for b in st.get("buttons") or [] if NEXT_RE.search(b.strip())), None)
        if not nxt:
            return _res("Needs you", [f"no Save and Continue button on '{step.replace('_', ' ')}': check the page"], notes, filled, pages, step)
        try:
            guard.check_nav(nxt, page, bool(getattr(tab, "review_seen", False)), NEXT_RE)
        except guard.SubmitRefused as e:
            return _res("Needs you", [str(e)], notes, filled, pages, step)
        sel = tab.eval("{" + forms.NEXT_JS + f"({json.dumps(NEXT_RE.pattern)})" + "}")
        if not sel or tab.click('[data-cb-next="1"]') != "ok":
            return _res("Needs you", [f"could not press '{nxt}': press it yourself, then run `fill next {item.get('id')}`"],
                        notes, filled, pages, step)
        sleep(1.5)
        tab.wait_ready(20)
        after = state(tab)
        if step_of(after) == step and after.get("errors"):
            return _res("Needs you", [f"Workday says: {e}" for e in after["errors"]], notes, filled, pages, step)
    return _res("Needs you", ["stopped after the page limit: check where the tab is"], notes, filled, pages, pages[-1] if pages else "")


def forms_page(tab) -> dict:
    st = state(tab)
    return {"url": st.get("url"), "text": st.get("text"), "review": step_of(st) == "review"}


def _res(verdict, reasons, notes, filled, pages, step, secret=None) -> dict:
    return {"verdict": verdict, "reasons": reasons, "notes": notes, "filled": max(filled, 0), "fields": 0,
            "steps": len(pages), "pages": pages, "step": step, "account_secret_name": secret}
