"""Fill one open form from start to finish: read, decide, act, read again.

    fill(tab, item, me)  -> {"fields": [...], "asks": [...], "clicks": [...], "notes": [...], "verdict", "reasons", ...}

Each round reads every visible field, takes an answer for each from the person's answer bank, then from an AI that must quote
the record (live.py), acts on it, and reads the page again, because an answer can make new questions appear. At the end the whole
page is read once more and compared with what was meant to be there: a field that does not hold its answer is set once again,
then reported. Nothing is assumed to have worked.

Every field ends in one state:
    ok       holds the answer, with where that answer came from
    kept     held something already (the site or the person put it there) and the record says nothing about it
    ask      needs an answer that is not on file
    click    the person's own act: a consent, terms, a signature
    skip     left empty on purpose (optional, or does not apply)
    failed   the page would not keep the answer
"""
from __future__ import annotations

import re
import time
from pathlib import Path

from .. import ai
from .. import answers as bank
from ..build import expired
from . import forms, guard, live, tabs
from .cdp import CDPError
from .guard import SubmitRefused

TYPED = {"text", "email", "tel", "url", "textarea", "search", "number", "date", "month", "contenteditable", "div", "time", "week"}
CHOICE = {"radio", "checkbox", "pills", "select", "combobox", "listbox"}
EDU_SECTION = re.compile(r"\beducation\b|\bschool(ing)?\b|academic", re.I)
JOB_SECTION = re.compile(r"\b(work|employment|professional) (experience|history)\b|^(experience|employment|work history)\b|previous (jobs?|employ)", re.I)
OPTIONAL_OPEN = re.compile(r"anything else|additional (information|comments|details)|comments?\b|message to|notes? (to|for)|tell us more", re.I)
PRIVATE_FIELD = re.compile(r"\b(ssn|sin number|social (security|insurance) (number|no)|national id\w*|passport (number|no)|licen[cs]e number|password|one-?time|verification code|security code|card number|cvv|iban|routing|sort code)\b", re.I)


ONE_ADDRESS = re.compile(r"^((your|home|mailing|current|postal) )?address\W*$", re.I)


def question(row: dict) -> str:
    return re.sub(r"\s+", " ", str(row.get("label") or "").split(" :: ")[0]).strip()


def key_of(row: dict) -> tuple:
    return (question(row).lower(), row.get("kind"), str(row.get("section") or "").lower(), row.get("nth", 0))


def read(tab, frs: list | None = None) -> list[dict]:
    """The page's fields; rows with the same question in the same section are numbered (first job, second job)."""
    frs = frs or tabs.frames(tab)
    rows, seen = tabs.dump(tab, frs), {}
    for r in rows:
        r["fr"] = frs[r["frame"]]
        k = (question(r).lower(), r.get("kind"), str(r.get("section") or "").lower())
        r["nth"] = seen[k] = seen.get(k, -1) + 1
    return rows


def number_blocks(rows: list[dict], rec) -> None:
    """Which job (or school) of the record each repeated block on the page is about: row["block"]. "Work Experience 2" is the second one,
    unless the block already names a job of the record, as after a resume parser: then it is that one."""
    from . import workday
    if not rec:
        return
    for rx, mine, name in ((JOB_SECTION, workday.experience_rows(rec), ("company", r"\b(company|employer|organi[sz]ation)\b")), (EDU_SECTION, workday.education_rows(rec), ("school", r"\b(school|university|college|institution)\b"))):
        blocks: dict[tuple, list[dict]] = {}
        for r in rows:
            sec = str(r.get("section") or "")
            if rx.search(sec):
                blocks.setdefault((sec, r.get("nth") or 0), []).append(r)
        named = {}
        for b, rs in blocks.items():
            for r in rs:
                v = bank.norm(str(r.get("value") or ""))
                if v and re.search(name[1], bank.norm(question(r))):
                    hit = [i for i, m in enumerate(mine) if bank.norm(str(m.get(name[0]) or "")) == v]
                    if len(hit) == 1:
                        named[b] = hit[0]
        used = set(named.values())
        for b, rs in blocks.items():
            m = re.search(r"(\d+)\W*$", b[0])
            n = named.get(b, int(m.group(1)) - 1 if m and 0 < int(m.group(1)) < 30 else b[1])
            if b not in named and n in used:  # another block is that job already
                n = next(i for i in range(len(used) + 1) if i not in used)
            used.add(n)
            for r in rs:
                r["block"] = n


# ------------------------------------------------------------------ deciding (pure)

def _history(row: dict, rec) -> tuple[str | None, str] | None:
    """Boxes inside a repeated job or school block: answered from that row of the record, never from the person as a whole.
    None when the box is not in such a block. (None, why) when it is and the record does not say."""
    from . import workday
    sec, q = str(row.get("section") or ""), bank.norm(question(row))
    n = int(row["block"] if row.get("block") is not None else row.get("nth") or 0)
    job, edu = bool(JOB_SECTION.search(sec)), bool(EDU_SECTION.search(sec))
    if not job and not edu or not rec:
        return None
    rows = workday.experience_rows(rec) if job else workday.education_rows(rec)
    if n >= len(rows):
        return None, "no more rows in your record"
    r = rows[n]
    start = bool(re.search(r"\b(start|from|began)\b", q))
    end = bool(re.search(r"\b(end|to|finish|graduat\w*|until)\b", q))
    when = r.get("start") if start else r.get("end") if end else None
    where = "your record: " + (f"{r.get('title')} at {r.get('company')}" if job else str(r.get("school") or ""))
    if start or end:
        if end and job and r.get("current"):
            return None, "you still work there"
        if not when:
            return None, "the date is not in your record"
        if re.search(r"\bmonth\b", q):
            if not when[0]:
                return None, "the month is not in your record"
            return (["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"][int(when[0]) - 1], where)
        if re.search(r"\byear\b", q):
            return when[1], where
        return None, "the form wants a full date"
    for rx, f in ((r"\b(company|employer|organi[sz]ation)\b", "company"), (r"\btitle\b|\bposition\b|\brole\b(?!.*current)", "title"), (r"\blocation|city\b", "location"),
                  (r"description|duties|responsibilit", "description")) if job else (
                 (r"\b(school|university|college|institution)\b", "school"), (r"\bdegree|qualification|credential\b", "degree"), (r"discipline|field|major|study|subject", "field")):
        if re.search(rx, q) and row.get("kind") not in ("radio", "checkbox"):
            return (str(r.get(f)), where) if r.get(f) else (None, f"the {f} is not in your record")
    if job and re.search(r"\bcurrent(ly)?\b", q) and row.get("kind") == "checkbox":
        return ("yes" if r.get("current") else "no"), where
    return None, "yours to fill in"


def _held(q: str, rec) -> str:
    """The certification in the record (confirmed, not expired) that the question names: a shared number or name, not just a shared common word."""
    common = {"certification", "certifications", "certificate", "certified", "certificates", "license", "licence", "licensed", "card", "section", "training", "course", "level", "class", "current",
              "valid", "active", "state", "national", "professional", "safety", "basic", "first"}
    asked = {w for w in re.findall(r"[a-z0-9+#]+", q.lower()) if (len(w) > 3 or w.isdigit()) and w not in common} | {w.lower() for w in re.findall(r"\b[A-Z][A-Z0-9]{2,}\b", q)}
    for c in getattr(rec, "certs", None) or []:
        if not isinstance(c, dict) or expired(c) or "unverified" in str(c.get("status") or "").lower():
            continue
        name = str(c.get("name") or "")
        if asked & set(re.findall(r"[a-z0-9+#]+", name.lower())):
            return name
    return ""


def decide(row: dict, answers: dict, ctx: dict, rec=None, files: dict | None = None, taken: set | None = None, ours: bool = False, keep: bool = False) -> dict:
    """What to do with one field: {"do": fill | file | keep | ask | live | click | skip | untick, "value", "why"}.
    ours: Callback set this value earlier in the same run. keep: the person has had this tab, so nothing they see is changed."""
    q, kind, opts = question(row), row.get("kind") or "text", row.get("options")
    has = str(row.get("value") or "").strip()
    need = bool(row.get("required"))
    if kind == "password" or PRIVATE_FIELD.search(q):
        return {"do": "click", "why": "yours: Callback does not type this"}
    if kind == "file":
        if has:
            return {"do": "keep", "why": "a file is attached"}
        taken = taken if taken is not None else set()
        if re.search(r"auto-?fill|import (your )?(resume|cv)|parse", f"{q} {row.get('near') or ''}", re.I) and not need:
            return {"do": "skip", "why": "an autofill upload: the form is filled field by field instead"}
        role = forms._file_role({"label": q if not forms.GENERIC_FILE_LABEL.match(q or "file") else "", "context": row.get("near") or ""}, taken)
        path = (files or {}).get(role) if role else None
        if path:
            taken.add(role)
            return {"do": "file", "value": path, "why": f"your {'resume' if role == 'resume' else 'cover letter'} for this role"}
        why = f"no {role} in the pack" if role else "a file that is not in your pack"
        return {"do": "ask" if need else "skip", "why": why, "file": True}
    if guard.SIGN_TEXT_RE.search(q) and not re.search(r"\bmiddle initial", q, re.I):
        return {"do": "click", "why": "a signature: yours"}
    first = str((row.get("options") or [""])[0])
    if kind == "checkbox" and len(opts or []) <= 1:
        if bank.classify(q, "checkbox")[0] == "marketing_optin":
            return {"do": "untick" if has and not keep else "skip", "why": "marketing messages: left off"}
        if guard.CONSENT_Q_RE.search(q + " " + first) or guard.LEGAL_RE.search(q + " " + first):
            return {"do": "click" if need or has else "skip", "why": "a consent or terms box: yours" + (" (the site ticked it already: check it)" if has else "")}
    hist = _history(row, rec)
    if hist:
        v, why = hist
        if has and (keep or not v):
            return {"do": "keep", "why": "already filled"}
        if v and kind == "checkbox" and len(opts or []) <= 1:  # "I currently work here"
            return {"do": "fill" if v == "yes" else "untick" if has else "skip", "value": True if v == "yes" else None, "why": why}
        return {"do": "fill", "value": v, "why": why} if v else {"do": "ask" if need else "skip", "why": why}
    bkind = "date" if row.get("mask") else "radio" if kind == "pills" else "select" if kind in ("listbox", "combobox") else kind
    r = bank.answer(q, answers, ctx, bkind, opts)
    st, why, v = r["status"], r.get("why") or "", r.get("value")
    if st == "needs_you" and r.get("key") in ("current_company", "current_title") and rec:
        from . import workday
        now = [x for x in workday.experience_rows(rec) if x.get("current")]
        v = now[0].get("company" if r["key"] == "current_company" else "title") if len(now) == 1 else None
        if v:
            st, why = "answered", "your record: your current job"
    if keep and has:
        return {"do": "keep", "why": "already filled"}
    if r.get("key") == "credential" and kind in CHOICE and not has:
        held = _held(q, rec)
        hint = f"your record lists {held}" if held else "nothing by that name is in your record"
        if guard.consent_question(q):  # not a plain "do you hold ...?"
            return {"do": "click" if need else "skip", "why": "a certification question: your click", "hint": hint}
        if held:
            return {"do": "fill", "value": "yes", "why": hint}
        if st != "answered":
            return {"do": "ask" if need else "skip", "why": hint}
    if st == "ignore":
        return {"do": "skip", "why": "not a question for you"}
    if st == "never_tick":
        return {"do": "click" if need or has else "skip", "why": why or "yours"}
    if st == "answered":
        if kind == "checkbox" and len(opts or []) <= 1:
            on = str(v).lower() in ("yes", "true")
            return {"do": "fill" if on else "untick" if has else "skip", "value": True if on else None, "why": why}
        return {"do": "fill", "value": v, "why": why, "key": r.get("key")}
    if has and not ours:
        return {"do": "keep", "why": "the site filled this in: check it" if kind in TYPED or kind in CHOICE else ""}
    if has:
        return {"do": "keep", "why": "set earlier"}
    if st == "skip":
        return {"do": "skip", "why": why}
    if OPTIONAL_OPEN.search(q) and not need:
        return {"do": "skip", "why": "optional"}
    if live.for_the_person(q, bkind if bkind != "select" else "select", opts, ctx.get("page_text") or ""):
        return {"do": "ask" if need else "skip", "why": why or live.for_the_person(q, bkind, opts, ctx.get("page_text") or ""), "key": r.get("key")}
    return {"do": "live", "why": why, "key": r.get("key")}


# ------------------------------------------------------------------ comparing what the page holds with what was meant

def _digits(s) -> str:
    return re.sub(r"\D", "", str(s or ""))


def same(row: dict, want) -> bool:
    """Does the page hold this answer? Reformatted phone numbers, numbers and links count; anything else must be equal."""
    got, kind = str(row.get("value") or "").strip(), row.get("kind")
    if isinstance(want, list):
        return {x.strip().lower() for x in got.split(" | ") if x.strip()} == {str(x).strip().lower() for x in want}
    if want is True:
        return bool(got)
    if want in (None, False):
        return not got
    w = re.sub(r"\s+", " ", str(want)).strip()
    g = re.sub(r"\s+", " ", got)
    if g.lower() == w.lower():
        return True
    if kind == "file":
        return bool(g) and Path(w).name.lower() in g.lower()
    if kind in CHOICE:
        return False
    if kind == "tel" or re.fullmatch(r"\+?[\d\s().-]{7,}", w):
        a, b = _digits(g), _digits(w)
        return len(a) >= 7 and (a.endswith(b) or b.endswith(a))
    if re.fullmatch(r"[\d,. ]+", w) and re.fullmatch(r"[^\d]{0,4}[\d,. ]+[^\d]{0,4}", g):
        plain = lambda s: bank.num(s.replace(",", "").replace(" ", ""))  # noqa: E731
        return plain(g) == plain(w)
    if re.match(r"https?://", w, re.I):
        strip = lambda u: re.sub(r"^https?://(www\.)?|/$", "", u.lower())  # noqa: E731
        return strip(g) == strip(w)
    return False


def holds(row: dict, f: dict) -> bool:
    """same(), and also a dropdown that shows its choice in short once closed: "United States +1" was pressed, "+1" is on show."""
    if same(row, f.get("value")):
        return True
    got, want = str(row.get("value") or "").strip().lower(), str(f.get("value") or "").strip().lower()
    return bool(got) and row.get("kind") in ("combobox", "listbox") and f.get("result") == "ok" and bool(f.get("picked")) and re.search(rf"(?:^|\s){re.escape(got)}$", want) is not None


RACE_Q, HISPANIC_Q = re.compile(r"\brac(e|ial)\b", re.I), re.compile(r"\bhispanic\b|\blatin[oax]\b", re.I)


def undoes(row: dict, d: dict, rows: list[dict]) -> bool:
    """US forms ask race only after "Hispanic/Latino? No", and declining it there takes that No back."""
    return bool(d["do"] == "fill" and d.get("key") == "eeo" and not row.get("required") and RACE_Q.search(question(row)) and re.search(bank.DECLINE_OPT, str(d.get("value")), re.I)
                and any(HISPANIC_Q.search(question(r)) and not RACE_Q.search(question(r)) for r in rows))


# ------------------------------------------------------------------ acting on one field

def _frame(tab, row: dict):
    return row.get("fr") or (lambda f: f[row["frame"]] if row["frame"] < len(f) else None)(tabs.frames(tab))


def _shown(tab, fr, sel, sleep, wait: float = 0.6) -> list[dict]:
    for _ in range(max(1, int(wait / 0.15))):
        got = fr.lib("options", sel) or []
        if got and not re.fullmatch(r"(loading|searching)\W*", got[0]["text"], re.I):
            return got
        sleep(0.15)
    return []


NO_OPTIONS = re.compile(r"^(no (options|results|matches|items)( found)?|nothing found|loading.*|searching.*|start typing.*|type to search.*)\W*$", re.I)


def open_list(tab, row: dict, sleep=time.sleep) -> list[str]:
    """Open a dropdown that shows its choices only when opened, read them, and close it again."""
    fr = _frame(tab, row)
    if not fr:
        return []
    try:
        tabs._click(tab, fr, row["sel"])
        got = _shown(tab, fr, row["sel"], sleep)
        if not got:
            tabs._click(tab, fr, row["sel"])
            got = _shown(tab, fr, row["sel"], sleep)
        tab.press("Escape")
    except (SubmitRefused, CDPError):
        return []
    return [o["text"] for o in got if not NO_OPTIONS.match(o["text"])]


def place_option(texts: list[str], value: str) -> str | None:
    """'Denver, CO' among a place search's results: the city and the region must both match, and only one result may."""
    parts = [p.strip() for p in str(value).split(",") if p.strip()]
    if not parts:
        return None
    city, region = parts[0].lower(), (parts[1] if len(parts) > 1 else "")
    names = {region.lower(), str(bank.REGION_NAMES.get(region.upper(), region)).lower()} - {""}
    hits = [t for t in texts if re.match(rf"{re.escape(city)}\b(?! (county|metro))", t.lower()) and (
        not names or any(re.search(rf"\b{re.escape(n)}\b", t.lower()[len(city):]) for n in names))]
    return hits[0] if len(hits) == 1 else None


def pick(tab, row: dict, value, sleep=time.sleep) -> str:
    """Choose one option in a dropdown by its exact text, typing to search when the list needs it."""
    fr, sel = _frame(tab, row), row["sel"]
    if not fr:
        return "missing"
    r = tabs._click(tab, fr, sel)
    if r != "ok":
        return r
    want = str(value)

    def choose(got):
        t = [o["text"] for o in got]
        exact = [x for x in t if x.strip().lower() == want.strip().lower()]
        return exact[0] if len(exact) == 1 else place_option(t, want) if "," in want else bank.pick_option(t, want) if not row.get("options") else None
    got = _shown(tab, fr, sel, sleep)
    if not got and not row.get("typed"):
        tabs._click(tab, fr, sel)
        got = _shown(tab, fr, sel, sleep)
    hit = choose(got)
    if not hit and row.get("kind") == "combobox":
        fr.lib("focusSelect", sel)
        tab.call("Input.insertText", {"text": want.split(",")[0]})
        for _ in range(12):
            sleep(0.25)
            got = [o for o in fr.lib("options", sel) or [] if not NO_OPTIONS.match(o["text"])]
            hit = choose(got)
            if hit:
                break
    if not hit:
        fr.lib("setNative", sel, "") if row.get("kind") == "combobox" else None
        tab.press("Escape")
        return "no option matches: " + " | ".join(o["text"] for o in got[:8])
    o = next(o for o in fr.lib("options", sel) if o["text"] == hit)  # read again: the list may have moved
    guard.check_answer(question(row), "combo", hit)
    if not tabs.press_option(tab, fr, o, sleep):
        tab.press("Escape")
        return "the choice could not be pressed: " + hit
    sleep(0.25)
    row["picked"] = hit
    return "ok"


def put(tab, row: dict, value, sleep=time.sleep) -> str:
    """Put one answer into one field. 'ok' or what went wrong; never raises for a refusal by the guard."""
    q, kind = question(row), row.get("kind")
    try:
        fr = _frame(tab, row)
        if not fr:
            return "missing"
        if kind == "file":
            oid = fr.object_id(row["sel"])
            if not oid:
                return "missing"
            tab.b.call("DOM.setFileInputFiles", {"objectId": oid, "files": [str(Path(value).expanduser().resolve())]}, fr.session)
            sleep(1.2)
            for wait in (1.5, 1.5, 0):
                u = fr.lib("upload", row["sel"], wait == 0) or {}
                if not u.get("held") or u.get("shown") or not u.get("drawn"):
                    break
                sleep(wait or 1.2)
            else:  # a drawn upload box that still shows no name
                row["unseen"] = not (fr.lib("upload", row["sel"]) or {"shown": True}).get("shown", True)
            return "ok"
        if kind in ("combobox", "listbox"):
            guard.check_answer(q, "combo", str(value))
            return pick(tab, row, value, sleep)
        if kind == "select":
            guard.check_answer(q, "select", str(value))
            r = fr.lib("pickSelect", row["sel"], "^" + re.escape(str(value)) + "$")
            return "ok" if str(r).startswith("ok") else str(r)
        if kind in ("radio", "checkbox", "pills"):
            opts, sels = row.get("options") or [], row.get("option_sels") or []
            wants = value if isinstance(value, list) else [opts[0]] if value in (True, False, None) and opts else [value]
            for w in wants:
                n = next((i for i, o in enumerate(opts) if str(o).strip().lower() == str(w).strip().lower()), None)
                if n is None or n >= len(sels):
                    return f"no option: {w}"
                if value is not False and value is not None:
                    guard.check_answer(q, "pill" if kind == "pills" else kind, str(w))
                    guard.check_answer(f"{q} {w}", "checkbox" if kind == "checkbox" else "radio", str(w))
                r = tabs._click(tab, fr, sels[n], allow=kind in ("radio", "checkbox"))
                if r != "ok":
                    return r
                sleep(0.08)
            return "ok"
        guard.check_answer(q, "text")
        v = str(value)
        if kind == "number":
            v = re.sub(r"[^\d.\-]", "", v)
        if kind in ("date", "month"):
            fr.lib("setNative", row["sel"], v)
            return "ok"
        r = tabs.type_value(tab, fr, row["sel"], v)
        return "ok" if r == "ok" or kind == "tel" else r
    except SubmitRefused as e:
        return f"refused: {e}"


# ------------------------------------------------------------------ the whole page

class Filler:
    """Fills the pages of one application and remembers every field across them."""

    def __init__(self, tab, item: dict, prof, me_dir: Path, asker=None, mode: str | None = None, given: dict | None = None, told: dict | None = None,
                 before: dict | None = None, failed: dict | None = None, keep: bool = False, sleep=time.sleep):
        self.tab, self.item, self.prof, self.sleep, self.keep = tab, item, prof, sleep, keep
        self.answers, self.rec, self.facts = prof.answers, prof.record, prof.facts
        self.mode = mode or ("ai" if asker else ai.choose(prof.answers))
        name = self.mode  # which AI: self.mode becomes "ai" below
        self.asker = asker or (lambda p: ai.ask(p, prof.answers, name=name))
        if self.mode not in ("agent", "off"):
            self.mode = "ai"
        self.given = given or {}          # answers the AI in the session took from the record: {question: {"value", "from"}}
        self.told = told or {}            # the person's own answers for this role: {question: value}
        self.before = before or {}        # question -> value that an earlier run put there
        self.failed = failed or {}        # question -> what the page showed instead of the answer when an earlier run gave up on it
        self.files = {k: v for k, v in (item.get("files") or {}).items() if v and Path(v).is_file()}
        self.record = live.record_text(me_dir, item)
        self.cache = live.Cache(Path(me_dir) / "live-answers.jsonl", self.record, item)
        self.fields: dict[tuple, dict] = {}
        self.notes: list[str] = []
        self.taken: set = set()
        self.asked_ai = 0

    def ctx(self, st: dict) -> dict:
        return {**self.item, "page_text": st.get("text") or ""}

    def _note(self, n: str) -> None:
        if n and n not in self.notes:
            self.notes.append(n)

    def _decide(self, row: dict, ctx: dict) -> dict:
        q = question(row)
        prev = self.fields.get(key_of(row))
        if prev and prev["do"] in ("fill", "file") and prev.get("tries", 0) >= 2:
            return prev
        if prev and prev["do"] == "file" and not row.get("value"):
            return prev  # the site dropped the file: the same one again, never the next one of the pack
        for told_q, v in self.told.items():
            if bank.same_question(told_q, q):
                return self._told(row, v)
        g = next((x for k, x in self.given.items() if bank.same_question(k, q)), None)
        ours = bool(prev) or any(bank.same_question(k, q) for k in self.before)
        wrong = bool(row.get("value")) and self.failed.get(q) == row.get("value")  # our own miss, not the person's answer: set it right or say it again
        d = decide(row, self.answers, ctx, self.rec, self.files, self.taken, ours or wrong, self.keep and not wrong)
        if d["do"] == "live" and g is not None:
            v, bad = live.check({"q": q, "kind": _live_kind(row), "options": row.get("options"), "max": row.get("max")}, g.get("value"), g.get("from"), self.record,
                                self.rec, self.facts, self.item.get("company") or "", self._name(), str(self.answers)[:20000])
            if v is not None and not bad:
                return {"do": "fill", "value": v, "why": f"your record: \"{str(g.get('from'))[:120]}\"", "ai": True}
            self._note(f"{q[:70]}: answer not used ({'; '.join(bad) or 'not one of the choices'})")
        return d

    def _told(self, row: dict, v) -> dict:
        """The person's own answer. A choice must be one the form offers."""
        kind, opts = row.get("kind"), row.get("options")
        if kind in CHOICE and opts and not (kind == "checkbox" and len(opts) <= 1):
            wants = v if isinstance(v, list) else [v]
            hit = [bank.pick_option(opts, x) for x in wants]
            if None in hit:
                return {"do": "ask", "why": f"your answer '{str(v)[:60]}' is not one of the choices"}
            v = hit if kind == "checkbox" else hit[0]
        return {"do": "fill", "value": v, "why": "your answer just now"}

    def _name(self) -> str:
        return str((self.answers.get("identity") or {}).get("legal_name") or "")

    def _act(self, row: dict, d: dict) -> dict:
        k = key_of(row)
        prev = self.fields.get(k)
        if prev and prev.get("do") == d["do"] and "asked" in prev and prev["asked"] == d.get("value") and (holds(row, prev) or prev["tries"] >= 2):
            return prev  # holds what was picked for this answer, or has had its two tries
        f = {**d, "asked": d.get("value"), "label": question(row), "kind": row.get("kind"), "required": bool(row.get("required")), "options": row.get("options"),
             "section": row.get("section") or "", "tries": (self.fields.get(k) or {}).get("tries", 0)}
        if d["do"] in ("fill", "file") and not same(row, d.get("value")):
            if row.get("kind") == "checkbox" and isinstance(d.get("value"), list) and row.get("value"):  # only the boxes that differ
                on = {x.strip().lower() for x in str(row["value"]).split(" | ")}
                want = {str(x).lower() for x in d["value"]}
                diff = [o for o in row.get("options") or [] if (o.lower() in on) != (o.lower() in want)]
                f["result"] = put(self.tab, row, diff, self.sleep)
            else:
                f["result"] = put(self.tab, row, d["value"], self.sleep)
            f["tries"] += 1
            f["changed"] = True
            if row.get("picked"):
                f["value"], f["picked"] = row["picked"], True
            if row.pop("unseen", None):
                self._note(f"{f['label'][:60]}: the page does not show the file's name; check that it is attached")
            if row.get("value") and f["result"] == "ok":
                self._note(f"{f['label'][:60]}: the site had '{str(row['value'])[:40]}', now your answer")
        elif d["do"] == "untick" and row.get("value"):
            f["result"] = put(self.tab, row, False, self.sleep)
            f["changed"] = True
        self.fields[k] = f
        return f

    def _live(self, rows: list[dict], st: dict) -> int:
        """Answers from the record for what the bank could not say. One question set, one call."""
        if not rows or self.mode != "ai":
            return 0
        qs = [{"id": f"q{i + 1}", "q": question(r), "kind": _live_kind(r), "options": (r.get("options") or None) if not (r.get("kind") == "checkbox" and len(r.get("options") or []) <= 1) else None,
               "required": bool(r.get("required")), "max": r.get("max")} for i, r in enumerate(rows)]
        try:
            self.asked_ai += 1
            res = live.answer(qs, {**self.item, "page_text": self.item.get("description") or st.get("text") or ""}, self.record, self.rec, self.facts, self.cache,
                              self.asker, self._name(), str(self.answers)[:20000])
        except ai.AIError as e:
            self._note(f"the AI did not answer ({str(e)[:80]}): its questions are listed instead")
            self.mode = "agent"
            return 0
        for x in res["findings"]:
            self._note(f"{x['q'][:70]}: an AI answer was dropped ({'; '.join(x['problems'])[:120]})")
        n = 0
        for q, r in zip(qs, rows):
            v = res["answers"].get(q["id"])
            k = key_of(r)
            if v is None:
                self.fields[k] = {**self.fields[k], "do": "ask" if r.get("required") else "skip", "why": "not in your record"}
                continue
            f = self._act(r, {"do": "fill", "value": v, "why": f"your record: \"{res['sources'].get(q['id'], '')[:120]}\"", "ai": True})
            n += bool(f.get("changed"))
        return n

    def page(self, tab=None) -> dict:
        """Fill the page that is open now. Returns what is still missing on it."""
        self.here: set = set()  # the uploads of this page: their boxes can go away while the file is still on its way
        got = self._rounds()
        for _ in range(2):
            if all(k in self.fields for k in got["rows"]):
                break
            got = self._rounds()  # a question that appeared after the last look
        return got

    def _rounds(self) -> dict:
        now: list[tuple] = []
        met: set = set()  # every question this page showed, even one that went away again
        for _ in range(5):
            frs = tabs.frames(self.tab)
            st = tabs.page_state(self.tab, frs)
            ctx = self.ctx(st)
            rows = read(self.tab, frs)
            number_blocks(rows, self.rec)
            rows.sort(key=lambda r: r.get("kind") != "file")  # uploads first: resume parsers rewrite other boxes
            now, todo, changed = [], [], 0
            for r in rows:
                k = key_of(r)
                now.append(k)
                met.add(k)
                prev = self.fields.get(k)
                if r.get("kind") in ("combobox", "listbox") and not r.get("options"):
                    if prev and prev.get("options") is not None:
                        r["options"] = prev["options"] or None
                    elif not r.get("value") and not guard.consent_question(question(r)):
                        r["options"] = open_list(self.tab, r, self.sleep) or None
                if prev and prev["do"] in ("ask", "skip", "click", "keep", "untick") and prev.get("ai_tried"):
                    continue
                if prev and prev.get("ai") and holds(r, prev):
                    continue
                d = prev if prev and prev.get("ai") else self._decide(r, ctx)
                if d.get("key") == "street" and d["do"] == "fill" and ONE_ADDRESS.search(question(r)) and not any(bank.classify(question(x), "text")[0] in ("city", "postal") for x in rows):
                    whole = bank.answer("Full address", self.answers, ctx, "text", None)  # the only address box of the form: a street alone is half an answer
                    if whole["status"] == "answered":
                        d = {**d, "value": whole["value"], "why": whole["why"]}
                if undoes(r, d, rows):
                    d = {"do": "skip", "why": "optional, left empty: declining here would also change your Hispanic/Latino answer"}
                if d["do"] == "live" and prev and prev.get("ai_tried"):
                    continue
                f = self._act(r, d)
                if r.get("options") is not None or r.get("kind") in ("combobox", "listbox"):
                    f["options"] = r.get("options") or []
                changed += bool(f.get("changed")) and f.get("tries", 0) <= 2
                f.pop("changed", None)
                if f["do"] == "live":
                    f["ai_tried"] = True
                    todo.append(r)
                if f["do"] == "file":
                    self.sleep(0.5)
            changed += self._live(todo, st)
            for f in self.fields.values():
                f.pop("changed", None)
            if not changed:
                break
            self.sleep(0.35)
        self.here |= {k for k in met if self.fields[k]["do"] == "file"}
        for k in met | self.here:
            f = self.fields[k]
            f["gone"] = k not in now
            if f["gone"] and f["do"] == "file":  # the upload box went away; the line with the file's name stays, or comes when the upload is done
                name = Path(str(f["value"])).name
                for _ in range(16):
                    if name in (tabs.page_state(self.tab).get("all") or ""):
                        break
                    self.sleep(0.5)
                else:
                    self._note(f"{f['label'][:60]}: the page does not show the file's name; check that it is attached")
                    name = ""
                f.update(gone=False, ok=bool(name), shown=name)  # no name on the page: never counted as attached
        return self._check(now)

    def _check(self, now: list[tuple]) -> dict:
        """Read the page again and compare every field with what was meant to be there."""
        picked = any(self.fields[k]["do"] == "fill" and self.fields[k].get("kind") in CHOICE for k in now if k in self.fields)
        self.sleep(0.9 if picked else 0.3)  # a choice can open another question, and some pages take their time
        for last in (False, True):
            rows = {key_of(r): r for r in read(self.tab)}
            wrong = []
            for k in now:
                f, r = self.fields.get(k), rows.get(k)
                if not f:
                    continue
                f["shown"] = str((r or {}).get("value") or "")
                if f["do"] in ("fill", "file"):
                    f["ok"] = bool(r) and holds(r, f)
                    if f["do"] == "file" and r is None:  # the site swapped the upload box for a line with the file's name
                        name = Path(str(f["value"])).name
                        f["ok"] = name in (tabs.page_state(self.tab).get("all") or "")
                        f["shown"] = name if f["ok"] else ""
                    if not f["ok"] and r is not None:
                        wrong.append((r, f))
            if last or not wrong:
                break
            for r, f in wrong:
                if not str(f.get("result")).startswith("refused"):
                    r["options"] = r.get("options") or f.get("options") or None
                    f["result"] = put(self.tab, r, f["value"], self.sleep)
                    f["value"], f["picked"] = r.get("picked") or f["value"], bool(r.get("picked"))
            self.sleep(0.4)
        missing = [self.fields[k] for k in now if k in self.fields and self.fields[k]["required"] and state(self.fields[k]) in ("ask", "failed", "click", "live")
                   and not (rows.get(k) or {}).get("value")]
        return {"missing": missing, "errors": self._errors(), "rows": rows}

    def _errors(self) -> list[str]:
        out = []
        for fr in tabs.frames(self.tab):
            try:
                out += [e for e in fr.lib("errors") or [] if e not in out]
            except CDPError:
                continue
        return out


def _live_kind(row: dict) -> str:
    return "date" if row.get("mask") else "radio" if row.get("kind") == "pills" else str(row.get("kind") or "text")


def state(f: dict) -> str:
    do = f.get("do")
    if do in ("fill", "file"):
        return "ok" if f.get("ok") else "failed"
    return {"keep": "kept", "untick": "skip", "live": "ask"}.get(do, do or "skip")


def summary(fields: list[dict]) -> dict:
    """The person's part of a filled form: questions to answer, clicks that are theirs, what an AI wrote."""
    asks, clicks, read_first, failed, check = [], [], [], [], []
    for f in fields:
        if f.get("gone"):
            continue
        s = state(f)
        base = {"question": f["label"], "kind": f.get("kind"), "options": f.get("options") or None, "why": f.get("why") or ""}
        if s == "ask" and f.get("required"):
            who = "record" if f.get("do") == "live" else "person"  # "record": no headless AI here, so the AI in the session looks it up
            asks.append({**base, "who": who, "key": f.get("key") or "", **({"file": True} if f.get("file") else {})})
        elif s == "click":
            clicks.append(f"{'sign' if guard.SIGN_TEXT_RE.search(f['label']) else 'tick or answer'}: {f['label'][:140]}" + (f" ({f['hint']})" if f.get("hint") else ""))
        elif s == "failed" and (f.get("required") or f.get("do") == "file" or f.get("shown")):
            refused = str(f.get("result") or "").startswith("refused")
            if f.get("do") == "file":
                failed.append(f"{f['label'][:80]}: the page does not show the file; check it, and attach {Path(str(f.get('value'))).name} yourself if it is missing")
                continue
            if str(f.get("result") or "").startswith("covered") and not f.get("shown"):
                failed.append(f"{f['label'][:80]}: a window lies over the form (often the cookie choice): close it, then run this again; the answer is '{str(f.get('value'))[:80]}'")
                continue
            shows = f"the page shows '{str(f['shown'])[:60]}' instead: change it" if f.get("shown") else "the page did not keep it"
            failed.append(f"{f['label'][:80]}: {'yours to choose' if refused else shows}; the answer is '{str(f.get('value'))[:80]}'")
        if s == "kept" and "the site filled this in" in (f.get("why") or "") and f.get("shown"):
            check.append(f"{f['label'][:70]}: the site put '{str(f['shown'])[:60]}' there and your record does not say; check it")
        if f.get("ai") and s == "ok" and len(str(f.get("value"))) > 60:
            read_first.append(f["label"])
    return {"asks": asks, "clicks": clicks, "failed": failed, "read_first": read_first, "check": check}
