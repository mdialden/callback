"""Guided setup: `callback next`. Code decides what is done, not the AI and not the person.

Eight stages, in order: install, essentials, first search, daily timer, record, answers, first application, inbox.
Every stage has a check that looks at the real thing (starts the private Python, builds a search from the answers, opens
the results, asks the computer's timer service, reads the record). A stage that passes leaves a receipt in me/receipts/.
Receipts are a history only: every `next` runs the checks again, so deleting, adding or editing a receipt changes nothing.
There is no command that marks a stage done. Stages after the first search can be postponed; they stay on the list.
"""
from __future__ import annotations

import json
import re
import shutil
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable

from . import __version__, install, paths


@dataclass
class Check:
    ok: bool
    evidence: str = ""                       # what proves it, in plain words
    problem: str = ""                        # what is missing or wrong, in plain words
    kind: str = "command"                    # command | ask | person | wait
    command: str = ""                        # the one command to run
    say: str = ""                            # what to tell or ask the person
    questions: list = field(default_factory=list)
    read: str = ""                           # the script or playbook the AI follows
    minutes: int | None = None


@dataclass
class Stage:
    key: str
    title: str
    minutes: int
    why: str
    check: Callable
    can_wait: bool = True


class Context:
    """The person's files, read once per command."""

    def __init__(self, me: Path | None = None):
        self.me = Path(me or paths.me_dir())
        self._prof = self._rows = None

    @property
    def prof(self):
        if self._prof is None:
            from .profile import load
            self._prof = load(self.me)
        return self._prof

    @property
    def rows(self) -> list[dict]:
        if self._rows is None:
            from .tracker import open_tracker
            try:
                self._rows = open_tracker(self.prof.answers.get("tracker")).rows()
            except Exception:  # noqa: BLE001
                self._rows = []
        return self._rows

    @property
    def open_rows(self) -> list[dict]:
        """Without the picks set aside because the search moved (area.py)."""
        from .tracker import OUTSIDE
        return [r for r in self.rows if r.get("status") != OUTSIDE]

    @property
    def level(self) -> str:
        from .ui import level
        try:
            return level(self.prof.guidance)
        except Exception:  # noqa: BLE001  (a damaged answers file is reported by its own stage)
            return "some_help"


def _filled(v) -> bool:
    if isinstance(v, dict):
        return any(_filled(x) for x in v.values())
    if isinstance(v, (list, tuple)):
        return any(_filled(x) for x in v)
    return v is not None and str(v).strip() != ""


# ---------------------------------------------------------------- 1 install

def check_install(c: Context) -> Check:
    every = install.parts()
    bad = [p for p in every if not p.ok and p.needed]
    if bad:
        return Check(False, problem="; ".join(f"{p.title}: {p.found}" for p in bad),
                     command="callback repair" if install.info() else paths.installer(),
                     say="I will set up Callback on this computer. It takes about three minutes and needs no administrator password.")
    ps = {p.key: p for p in every}
    text = ps["python"].found if "python" in ps else "all parts work"
    b = ps.get("browser")
    return Check(True, text + ("" if not b or b.ok else f". Browser: {b.found}; PDFs and form filling wait for it"))


# ---------------------------------------------------------------- 2 essentials

def check_essentials(c: Context) -> Check:
    from . import essentials
    ok, evidence, ask = essentials.check(c.prof)
    if ok:
        return Check(True, evidence)
    return Check(False, problem="Callback does not know yet: " + ", ".join({"work": "what work", "place": "where", "mode": "on-site or remote"}[q["field"]] for q in ask) + ".",
                 kind="ask", questions=[q["question"] for q in ask],
                 command='callback essentials --work "<their words>" --place "<city, state or country>" --mode <onsite, hybrid, remote or any>',
                 say="Three questions, then we look for real jobs.")


# ---------------------------------------------------------------- 3 first search

def _runs(c: Context) -> list[Path]:
    base = c.me / "runs"
    return sorted((d for d in base.iterdir() if (d / "raw.json").is_file()), reverse=True) if base.is_dir() else []


def _json(p: Path, default):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def check_search(c: Context) -> Check:
    """One good run is enough: a later day without internet does not undo the setup (callback repair reports that)."""
    first = None
    for d in _runs(c)[:30] or [None]:
        for x in (d, d and d / EARLIER):
            if x is not d and not (x and (x / "raw.json").is_file()):
                continue
            ck = _one_run(c, x)
            if ck.ok:
                return ck
            first = first or ck
    return first


EARLIER, FAILED = "earlier", "failed-search.json"


def _real(raw) -> list[dict]:
    return [r for r in raw if re.match(r"https?://", str(r.get("url") or "")) and r.get("title")]


def _read(report: dict) -> list[str]:
    return [k for k, v in report.items() if k != "pasted" and v.get("found")]


def _broken(report: dict) -> list[str]:
    return [f"{k} ({v.get('status')})" for k, v in report.items() if v.get("status") not in ("ok", "by hand", "later")]


def keep_finished(d: Path, rows: list[dict], report: dict) -> bool:
    """Called before a search saves its results in the folder of its day. A search that finished earlier that day stays
    finished. True: no job site answered now, so the earlier results stay where they are and the failure is noted next to
    them. A search that did read the sites but found nothing takes their place; the finished one moves to earlier/."""
    failed = not _read(report) and bool(_broken(report))
    (d / FAILED).unlink(missing_ok=True)
    if not (d / "raw.json").is_file() or not _one_run(Context(), d).ok:
        return False
    if failed:
        paths.write_whole(d / FAILED, json.dumps({"at": datetime.now().isoformat(timespec="seconds"), "sources": report}, indent=1))
        return True
    if not _real(rows):
        (d / EARLIER).mkdir(exist_ok=True)
        for name in ("raw.json", "sources.json", "scored.json", "selected.json"):
            if (d / name).is_file():
                shutil.copy2(d / name, d / EARLIER / name)
    return False


def last_search_problem(c: Context) -> Check | None:
    """What went wrong in the newest search, when an earlier one was fine. It is a problem of its own, not a step undone."""
    d = next(iter(_runs(c)), None)
    if d is None:
        return None
    failed = _json(d / FAILED, {}).get("sources")
    ck = _unread(failed) if failed else _one_run(c, d)
    return None if ck.ok or ck.command == "callback score" else ck  # not sorted yet: the search is still going


def _unread(report: dict) -> Check:
    broken = _broken(report)[:4]
    return Check(False, problem="The last search could not read any job site" + (": " + ", ".join(broken) if broken else "") + ".",
                 command="callback repair", minutes=5,
                 say="The search ran but no job site answered. I will check what is wrong and fix what I can.")


def _one_run(c: Context, d: Path | None) -> Check:
    go = Check(False, problem="No search has run on this computer yet.", command="callback daily", minutes=5,
               say="Now the scraper reads the job sites for your work and place. It takes a few minutes.")
    if d is None:
        return go
    raw, report = _json(d / "raw.json", None), _json(d / "sources.json", {})
    if not isinstance(raw, list):
        go.problem = f"The results of the last search are damaged ({d.name})."
        return go
    real, read = _real(raw), _read(report)
    if not read:
        return _unread(report)
    if not real:
        go.problem = f"The last search read {len(read)} job sites but found nothing that fits."
        go.command = "callback search --broaden"
        go.say = "Nothing fits those words yet. I will look for related job titles too. You can also change the work or the place."
        return go
    if not (d / "scored.json").is_file():
        go.problem = f"{len(real)} openings were found but not sorted yet."
        go.command, go.minutes, go.say = "callback score", 1, "Now I sort them so the best ones come first."
        return go
    picked = _json(d / "selected.json", [])
    tracked = len(c.open_rows)
    return Check(True, f"{len(real)} openings from {len(read)} job sites on {d.parent.name if d.name == EARLIER else d.name}, {max(len(picked), tracked)} picked for you")


# ---------------------------------------------------------------- 4 timer

def check_timer(c: Context) -> Check:
    from . import schedule
    h = schedule.health()
    st, at = h["state"], h["at"]
    when = f"{at[0]:02d}:{at[1]:02d}" if at else ""
    if st == "ok":
        return Check(True, f"Runs by itself every day at {when}. The computer's own timer ({h['kind']}) {h['detail']}")
    install_it = "callback schedule install --yes" + (f" --hour {at[0]} --minute {at[1]}" if at else "")
    ck = Check(False, kind="ask", command=install_it, minutes=1,
               problem="Nothing runs by itself yet.",
               say="Do you want this search to run by itself every morning? It only looks for jobs and saves them. It never applies "
                   "and never sends anything.",
               questions=["Do you want this search to run by itself every morning? What time suits you? The usual time is 7:00."])
    if st in ("waiting", "running"):
        ck.kind, ck.command, ck.questions = "wait", "callback next", []
        ck.problem = "The first automatic run is going now, to prove that the timer works." if st == "running" else "The timer is set. Its first test run is about to start."
        ck.say, ck.minutes = "Your computer is running its first search by itself. Check again in about three minutes.", 3
    elif st == "off":
        ck.command, ck.problem = "callback schedule start", "The timer is there, but the stop switch is on, so nothing runs."
    elif st == "other":
        ck.problem = f"Another copy of Callback on this computer already uses the timer ({h['folder']})."
        ck.questions = ["Another copy of Callback already runs every day. Should this copy take over?"]
    elif st == "moved":
        ck.kind, ck.questions = "command", []
        ck.problem, ck.say = "The Callback folder was moved, so the timer points at the old place.", "I will point the daily timer at this folder again."
    elif st in ("failed", "silent"):
        ck.kind, ck.questions = "command", []
        where = schedule.protected_folder()
        ck.problem = f"The timer is set, but it does not work: {h['detail']}."
        ck.say = "The automatic run did not work. I will set it up again and test it again."
        if where:
            ck.kind = "person"
            ck.problem += f" The Callback folder is in {where}, and a Mac does not let programs that run by themselves open {where}."
            ck.say = f"Please move the callback folder out of {where} into your home folder. Then open it there and run: {paths.installer()}"
            ck.command = ""
    return ck


# ---------------------------------------------------------------- 5 record

def check_record(c: Context) -> Check:
    r = c.prof.record
    ck = Check(False, kind="ask", read="blocks/04-record.md", minutes=10,
               say="Next is your work history. A resume makes it quick: give me the file, or paste it. If you have none, tell me about one job "
                   "at a time.",
               questions=["Do you have a resume, a LinkedIn page or anything else about your work? If not, tell me about your last job."])
    good = [j for j in r.jobs if j.employer and "<" not in j.employer and j.title and re.search(r"(19|20)\d\d", str(j.start or "")) and (j.duties or j.results)]
    half = [j.employer or j.title for j in r.jobs if j not in good and "<" not in (j.employer or j.title or "<")]
    other = len([e for e in r.education if e.get("school") and "<" not in e["school"]]) + len([s for s in r.skills if s.get("skill")])
    name = c.prof.name
    if not good and other < 3:
        ck.problem = "Your record is empty." if not half else f"These jobs miss a title, dates or what you did: {', '.join(half)}."
        return ck
    if half:
        ck.problem, ck.minutes = f"These jobs miss a title, dates or what you did: {', '.join(half)}.", 3
        ck.questions = [f"For {half[0]}: what was your exact title, when did you start and finish, and what did you do on a normal day?"]
        return ck
    if not name:
        ck.problem, ck.minutes = "Your record has no name on it.", 1
        ck.questions = ["What name should be on your resume?"]
        return ck
    return Check(True, f"{len(good)} job{'s' if len(good) != 1 else ''} with titles, dates and duties, plus {other} schools and skills")


# ---------------------------------------------------------------- 6 answers, in short pieces

# (piece, script, [(field for the person, places it can be in answers.yaml, question)])
PIECES = [
    ("How to reach you", "blocks/05-question-bank.md, part 5a", [
        ("identity.legal_name", ("identity.legal_name",), "What is your full legal name?"),
        ("identity.email", ("identity.email",), "Which email should applications use?"),
        ("identity.phone", ("identity.phone",), "What phone number should applications use, with the country code?")]),
    ("Right to work", "blocks/03-where.md", [
        ("eligibility.work_authorization", ("eligibility.work_authorization", "places.work_authorization"),
         "Are you allowed to work in the country you named, and on what basis?"),
        ("eligibility.sponsorship_now", ("eligibility.sponsorship_now", "places.sponsorship"), "Will you need visa sponsorship now or later?")]),
    ("Hours and start date", "blocks/05-question-bank.md, part 5c", [
        ("goal.employment_types", ("goal.employment_types",), "Full-time, part-time, casual, contract, seasonal, apprenticeship, or a mix?"),
        ("schedule.earliest_start", ("schedule.earliest_start",), "What is your earliest start date?")]),
    ("Pay", "blocks/05-question-bank.md, part 5d", [
        ("pay.by_region", ("pay.by_region", "pay.floor"), "What is the lowest pay you would accept, and your target? Hourly or yearly?")]),
    ("What to avoid", "blocks/06-exclusions.md", [
        ("goal.deal_breakers", ("goal.deal_breakers",), "What would make you turn a job down? Are there employers you will not work for?")]),
]


def _at(d: dict, path: str):
    for k in path.split("."):
        d = d.get(k) if isinstance(d, dict) else None
    return d


def _answered(answers: dict, places: tuple) -> bool:
    for p in places:
        v = _at(answers, p)
        if p in ("pay.by_region", "eligibility.work_authorization") and isinstance(v, list):
            want = "floor" if p.startswith("pay") else "status"
            if any(isinstance(x, dict) and _filled(x.get(want)) or isinstance(x, str) and x.strip() for x in v):
                return True
        elif _filled(v):
            return True
    return False


def check_answers(c: Context) -> Check:
    a = c.prof.answers
    skipped = " ".join(str(x) for x in a.get("needs_you") or []).lower()
    total = left_blank = 0
    todo = []
    for title, script, fields in PIECES:
        missing = []
        for key, places, q in fields:
            total += 1
            if _answered(a, places):
                continue
            if key.lower() in skipped:
                left_blank += 1
            else:
                missing.append((key, q))
        if missing:
            todo.append((title, script, missing))
    if not todo:
        return Check(True, f"{total - left_blank} of {total} standard answers filled" + (f", {left_blank} left for you to decide later" if left_blank else ""))
    title, script, missing = todo[0]
    return Check(False, kind="ask", read=script, minutes=2 * len(todo), problem=f"Still open: {', '.join(t for t, _, _ in todo)}.",
                 say=f"Forms ask the same things every time. Now: {title.lower()}. You can skip any question.",
                 questions=[q for _, q in missing],
                 command="write the answers to me/answers.yaml (" + ", ".join(k for k, _ in missing)
                         + "); for a skipped one add its field name to needs_you, then run: callback next")


# ---------------------------------------------------------------- 7 first application

SENT = ("submitted", "confirmed", "replied", "interview", "offer", "accepted", "rejected")


def _apply_step(c: Context, ck: Check) -> Check | None:
    """The `callback apply` way: practice form, pick, fill, the person's Submit. None when there is no job yet, no browser, or the person said no to one."""
    from .build import find_chrome
    from .fill.apply import SENT_V, practice_memo
    level = (c.prof.answers.get("permissions") or {}).get("L4")
    if not c.open_rows or not find_chrome() or level is False or str(level).strip().lower() in ("no", "false"):
        return None
    ck.read = "playbooks/08-tab-fill.md"
    if not practice_memo(c.me):
        ck.problem, ck.minutes = "The form-filling browser has not been tried on this computer yet.", 2
        ck.say = "A browser window opens and fills a practice form that lives on this computer, with a made-up person. Nothing is sent. Look at the window: this is how real forms will look."
        ck.command = "callback apply --practice"
        return ck
    st = {i: r for i, r in (_json(c.me / "apply" / "state.json", {}).get("roles") or {}).items() if r.get("verdict") and r["verdict"] != SENT_V}
    if st:
        ck.problem = "The first application is not sent yet."
        ck.command, ck.say = "callback apply --json", "This carries on with the open forms. Do the one thing in `next`; the person presses Submit, then `callback apply --submitted`."
        return ck
    ck.kind = "ask"
    ck.questions = ["Which of these jobs should we apply to first?"]
    yes = "" if c.prof.permission("L4") else " --yes"
    if yes:
        ck.questions.append("May Callback open a browser window and fill application forms for you? You check every form and press Submit yourself.")
    ck.say, ck.command = "Pick one job. The resume, the letter and the form are done for you, up to the Submit button.", f"callback apply <number of the job>{yes} --json"
    return ck


def check_application(c: Context) -> Check:
    packs = c.me / "packs"

    def pack(rid) -> bool:
        d = packs / str(rid)
        return d.is_dir() and any(f.stat().st_size for f in d.iterdir() if f.is_file())

    sent = [r for r in c.rows if r.get("status") in SENT and (pack(r.get("id")) or r.get("verified") == "yes")]
    if sent:
        r = next((x for x in sent if x.get("verified") == "yes"), sent[0])
        proof = f"confirmed: {r.get('evidence_ref')}" if r.get("verified") == "yes" else "you said you sent it; no confirmation email or page seen yet"
        return Check(True, f"{r.get('title')} at {r.get('company')} ({proof})")
    ck = Check(False, problem="No application has gone out yet.", minutes=15)
    auto = _apply_step(c, ck)
    if auto:
        return auto
    ready = [r for r in c.rows if r.get("status") in ("ready", "filled") and pack(r.get("id"))]
    fix = [r for r in c.rows if r.get("status") == "packed"]
    if ready:
        r = ready[0]
        ck.kind, ck.minutes = "person", 10
        ck.problem = f"The application for {r.get('title')} at {r.get('company')} is ready. Only you can send it."
        ck.say = f"Open {r.get('url')}, attach the files from me/packs/{r.get('id')}, check everything and press Submit yourself. Then tell me."
        ck.command = f"callback track update {r.get('id')} --status submitted"
        ck.read = "playbooks/08-tab-fill.md"
    elif fix:
        r = fix[0]
        ck.problem = f"The resume for {r.get('title')} at {r.get('company')} did not pass its check. See me/packs/{r.get('id')}/claims.md."
        ck.command, ck.say, ck.read = f"callback tailor {r.get('id')}", "One line needs fixing before the resume can go out.", "playbooks/04-tailor.md"
    elif c.open_rows:
        ck.kind, ck.read = "ask", "playbooks/04-tailor.md"
        ck.questions = ["Which of these jobs should we apply to first?"]
        ck.say, ck.command = "Pick one job. I will make a resume and cover letter for it.", "callback tailor <number of the job>"
    else:
        ck.command, ck.say = "callback score", "First I pick the jobs worth applying to."
    return ck


# ---------------------------------------------------------------- 8 inbox

def check_inbox(c: Context) -> Check:
    last = _json(c.me / "runs" / "inbox-last.json", {})
    linked = _json(c.me / "connect.json", {})
    if last.get("ok") and (last.get("messages") or last.get("source") in ("imap", "gmail", "outlook")):
        return Check(True, f"Read {last['messages']} messages on {str(last.get('at'))[:10]} ({last.get('source')})")
    ck = Check(False, kind="ask", read="playbooks/10-email.md", minutes=5, command="callback connect email <their address>",
               problem="Callback cannot see replies yet.",
               say="Callback can read your job email, so it sees confirmations and replies by itself. It only reads. You can say no.",
               questions=["Do you want me to watch your email for replies from employers? Which address do you use for applications?"])
    if linked.get("pending"):
        ck.kind, ck.questions, ck.command = "command", [], "callback connect check"
        ck.problem = "The email sign-in is half done: the code still has to be typed on Microsoft's page."
        return ck
    if linked.get("email"):
        ck.kind, ck.questions, ck.command = "command", [], "callback inbox"
        ck.problem = "Your email is connected, but no message was read yet."
    if last:
        ck.problem = f"The last try to read your email did not work: {last.get('why') or 'no messages came back'}."
    return ck


STAGES = [
    Stage("install", "Install Callback", 3, "This puts a real job scraper on your computer.", check_install, can_wait=False),
    Stage("essentials", "Three questions", 1, "The search needs to know what to look for, and where.", check_essentials, can_wait=False),
    Stage("first_search", "First search", 5, "Real jobs first. Everything else can wait until you have seen some.", check_search, can_wait=False),
    Stage("timer", "Search every day by itself", 1, "New jobs get most replies in the first days. The timer finds them for you.", check_timer),
    Stage("record", "Your work history", 10, "Every resume is written from this, and only from this.", check_record),
    Stage("answers", "Standard answers", 10, "Forms ask the same questions again and again. You answer them once.", check_answers),
    Stage("application", "First application", 15, "One job, a checked resume and cover letter, and you press Submit.", check_application),
    Stage("inbox", "Watch for replies", 5, "Callback sees confirmations and replies, and reminds you to follow up.", check_inbox),
]
BY_KEY = {s.key: s for s in STAGES}


# ---------------------------------------------------------------- receipts and postponing

def _receipts() -> Path:
    return paths.me("receipts")


def write_receipt(stage: Stage, ck: Check) -> None:
    if paths.ROOT / "examples" in paths.me_dir().resolve().parents:
        return  # looking at a made-up person changes nothing
    f = _receipts() / f"{stage.key}.json"
    old = _json(f, {})
    now = datetime.now().isoformat(timespec="seconds")
    if old.get("evidence") == ck.evidence and old.get("passed"):
        return
    try:
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps({"stage": stage.key, "title": stage.title, "passed": True, "first_passed": old.get("first_passed") or now,
                                 "checked": now, "evidence": ck.evidence, "callback": __version__,
                                 "note": "A history of what the check saw. Callback runs the check again every time."}, indent=1, ensure_ascii=False),
                     encoding="utf-8")
    except OSError:
        pass


def postponed() -> dict:
    got = _json(_receipts() / "postponed.json", {})
    return {k: v for k, v in got.items() if k in BY_KEY and BY_KEY[k].can_wait} if isinstance(got, dict) else {}


def postpone(key: str, on: bool = True) -> str:
    if key not in BY_KEY:
        return f"No step called {key}. The steps are: {', '.join(BY_KEY)}."
    s = BY_KEY[key]
    if on and not s.can_wait:
        return f"\"{s.title}\" cannot wait: nothing works without it."
    got = postponed()
    if on:
        got[key] = datetime.now().isoformat(timespec="seconds")
    else:
        got.pop(key, None)
    _receipts().mkdir(parents=True, exist_ok=True)
    (_receipts() / "postponed.json").write_text(json.dumps(got, indent=1), encoding="utf-8")
    return (f"OK, \"{s.title}\" can wait. It stays on the list. To do it: callback next --now {key}" if on else f"\"{s.title}\" is back on the list.")


# ---------------------------------------------------------------- the machine

def look(c: Context | None = None) -> dict:
    """Run every check. {'state': action|wait|later|finished, 'stage', 'check', 'stages': [...], 'postponed', 'also': Check or None}"""
    c = c or Context()
    v = _look(c)
    v["also"] = None
    if any(r["key"] == "first_search" and r["state"] == "done" for r in v["stages"]):
        try:
            v["also"] = last_search_problem(c)
        except Exception:  # noqa: BLE001  (a damaged file in a later run does not stop `next`)
            pass
    return v


def _look(c: Context) -> dict:
    later = postponed()
    rows, current, cur_check = [], None, None
    blocked = False
    for i, s in enumerate(STAGES):
        if blocked:  # the first three depend on each other: checking further would only repeat the same problem
            rows.append({"key": s.key, "title": s.title, "number": i + 1, "state": "todo", "minutes": s.minutes, "evidence": ""})
            continue
        try:
            ck = s.check(c)
        except Exception as e:  # noqa: BLE001  (a damaged file must show up as a problem in its stage, not as a crash)
            from .ui import friendly_error
            lines = friendly_error(e, s.title, c.me)
            ck = Check(False, problem=lines[0], kind="command", command="callback repair", say=" ".join(lines[:2]))
        if ck.ok:
            write_receipt(s, ck)
            state = "done"
        elif s.key in later:
            state = "later"
        else:
            state = "todo"
            waiting = ck.kind == "wait"
            if current is None and not waiting:
                current, cur_check, state = s, ck, "now"
            elif waiting:
                state = "running"
            if not s.can_wait:
                blocked = True
        rows.append({"key": s.key, "title": s.title, "number": i + 1, "state": state, "minutes": ck.minutes or s.minutes,
                     "evidence": ck.evidence, "problem": ck.problem, "_check": ck})
    waits = [r for r in rows if r["state"] == "running"]
    if current is None and waits:
        r = waits[0]
        return {"state": "wait", "stage": BY_KEY[r["key"]], "check": r["_check"], "stages": rows, "postponed": list(later)}
    if current is None:
        left = [r["key"] for r in rows if r["state"] == "later"]
        return {"state": "later" if left else "finished", "stage": None, "check": None, "stages": rows, "postponed": left}
    return {"state": "action", "stage": current, "check": cur_check, "stages": rows, "postponed": list(later)}


def number(stage: Stage) -> int:
    return STAGES.index(stage) + 1


def as_json(v: dict) -> dict:
    rows = [{k: x for k, x in r.items() if not k.startswith("_") and x not in ("", None)} for r in v["stages"]]
    out: dict = {"finished": v["state"] in ("finished", "later"), "state": v["state"]}
    if v["stage"]:
        s, ck = v["stage"], v["check"]
        out["stage"] = {"key": s.key, "title": s.title, "number": number(s), "of": len(STAGES), "minutes": ck.minutes or s.minutes,
                        "can_wait": s.can_wait}
        out["why"] = s.why
        out["problem"] = ck.problem
        out["action"] = {k: x for k, x in {"kind": ck.kind, "command": ck.command, "say": ck.say, "questions": ck.questions,
                                           "read": ck.read}.items() if x}
        if s.can_wait:
            out["if_the_person_wants_to_wait"] = f"callback next --later {s.key}"
    if v.get("also"):
        ck = v["also"]
        out["also"] = {"problem": ck.problem, "command": ck.command, "say": f"{ck.say} The first search stays done: the earlier jobs are still there."}
    out["running"] = [r["title"] for r in v["stages"] if r["state"] == "running"]
    out["postponed"] = v["postponed"]
    out["stages"] = rows
    out["rule"] = "Only this command decides what is done. Do the action, then run callback next again."
    return out


def _mins(n: int) -> str:
    return f"about {n} minute{'s' if n != 1 else ''}"


MARKS = {"done": "done", "now": "next", "todo": "", "later": "postponed", "running": "running now"}


def table(v: dict) -> str:
    from .ui import table as t
    return t(["Step", "What", "Time", "State"], [[r["number"], r["title"], f"{r['minutes']} min", MARKS[r["state"]]] for r in v["stages"]])


def _also_lines(v: dict) -> list[str]:
    ck = v.get("also")
    return [f"Also: {ck.problem} Your earlier jobs are still there. Run: {ck.command}"] if ck else []


def as_text(v: dict, level: str = "some_help", full: bool = False) -> str:
    """The same facts at three lengths. The level changes the words, never the checks."""
    out: list[str] = []
    n, done = len(STAGES), sum(r["state"] == "done" for r in v["stages"])
    s, ck = v["stage"], v["check"]
    if v["state"] in ("finished", "later"):
        if v["state"] == "finished":
            out.append(f"Finished. All {n} steps are done and checked.")
        else:
            names = ", ".join(f"{BY_KEY[k].title} (callback next --now {k})" for k in v["postponed"])
            out.append(f"Finished for now: {done} of {n} steps are done and checked. Postponed: {names}.")
        out.append("Each day: callback daily finds and sorts new jobs, callback status shows what needs you.")
        out += _also_lines(v)
        if full:
            out += ["", table(v)]
        return "\n".join(out)
    mins = ck.minutes or s.minutes
    do = {"command": "Run", "ask": "Then run", "person": "After you have done it, run", "wait": "Check again with"}[ck.kind]
    if level == "just_do_it":
        out.append(f"{number(s)}/{n} {s.title} (~{mins} min). {ck.problem}")
        out += [f"? {q}" for q in ck.questions]
        if ck.kind == "person" and ck.say:
            out.append(ck.say)
        if ck.command:
            out.append(f"> {ck.command}")
    else:
        out.append(f"Step {number(s)} of {n}: {s.title}, {_mins(mins)}.")
        if level == "step_by_step":
            out += ["", f"Why: {s.why}", f"Where we are: {ck.problem}"]
            out += ["", ck.say] if ck.say else []
        else:
            out.append(f"{ck.problem} {s.why}")
            out += [ck.say] if ck.say and ck.kind != "ask" else []
        if ck.questions:
            out += ["", "Question:" if len(ck.questions) == 1 else "Questions:"] + [f"- {q}" for q in ck.questions]
        if ck.command:
            out += ["", f"{do}: {ck.command}"]
        if s.can_wait and ck.kind != "wait":
            out.append(f"Not now? callback next --later {s.key}")
    run = [r["title"] for r in v["stages"] if r["state"] == "running"]
    if run and v["state"] != "wait":
        out.append(f"Running in the background: {', '.join(run)}.")
    out += _also_lines(v)
    if v["postponed"]:
        out.append("Postponed: " + ", ".join(BY_KEY[k].title for k in v["postponed"]) + ".")
    if full or level == "some_help":
        out += ["", table(v)]
    elif level == "step_by_step":
        out += ["", f"Done so far: {done} of {n} steps."]
    return "\n".join(out)


def _briefing_line() -> str:
    """Counts only: a briefing quotes strangers, and this text goes to an AI tool before anybody asked for it."""
    from . import briefing
    try:
        b = briefing.unread()
        if not b:
            return ""
        n = b.get("counts") or {}
        return (f"There is a briefing from {b['day']} that the person has not seen: {n.get('replies', 0)} replies need them, {n.get('jobs', 0)} jobs worth a look, "
                f"{n.get('follow', 0)} follow-ups due" + (f", {n['broken']} parts did not work" if n.get("broken") else "") +
                ". Unless they came for something else, run callback briefing, show it, and go through it with them, first thing first (playbooks/15-daily-loop.md).\n")
    except Exception:  # noqa: BLE001
        return ""


def hook_text(v: dict) -> str:
    """Short text an AI tool reads when a session starts."""
    news = _briefing_line() + "".join(f"{x}\n" for x in _also_lines(v))
    if v["state"] in ("finished", "later"):
        late = f" Postponed: {', '.join(v['postponed'])}." if v["postponed"] else ""
        return f"{news}Callback is installed and set up.{late} Start with: " + ("callback briefing" if "callback briefing" in news else "callback status")
    s, ck = v["stage"], v["check"]
    return (news + f"Callback setup is at step {number(s)} of {len(STAGES)}: {s.title}. {ck.problem}\n"
            "Run callback next --json (or scripts/cb next --json) and do the one action it gives, then run it again. "
            "Do not decide yourself that a step is done.")


def open_items(v: dict) -> list[tuple[str, str]]:
    """(what, command) for the status table: the current step, what is running, and everything postponed."""
    out = []
    for r in v["stages"]:
        if r["state"] == "done":
            continue
        label = f"Step {r['number']} of {len(STAGES)}: {r['title']} ({_mins(r['minutes'])})" + (", postponed" if r["state"] == "later" else "")
        out.append((label, f"callback next --now {r['key']}" if r["state"] == "later" else "callback next"))
    if v.get("also"):
        out.append((v["also"].problem, v["also"].command))
    return out


# ---------------------------------------------------------------- a person alone in a terminal

def top_jobs(c: Context, n: int = 5) -> list[dict]:
    from .area import open_only
    for d in _runs(c):
        got = open_only(_json(d / "selected.json", []), c.rows)
        if got:
            return got[:n]
    for d in _runs(c):
        got = open_only(_json(d / "scored.json", []), c.rows)
        if got:
            return sorted(got, key=lambda j: -(j.get("fit_score") or 0))[:n]
    return []


def guide(run: Callable[[list[str]], int], ask=input, out=print) -> int:
    """Do the steps one after another in the terminal, asking before each. Stops where an AI tool or the person is needed."""
    tried: dict[str, int] = {}
    shown = False
    known = shutil.which("callback") is not None  # right after an install, only new windows know the command
    while True:
        c = Context()
        v = look(c)
        s, ck = v["stage"], v["check"]
        if not shown and any(r["key"] == "first_search" and r["state"] == "done" for r in v["stages"]):
            shown = True
            jobs = top_jobs(c)
            if jobs:
                out("\nYour first jobs:")
                for j in jobs:
                    out(f"- {j.get('title')}, {j.get('company')} ({j.get('location') or 'place not given'})\n  {j.get('url')}")
                out("All of them, in a page you can click: " + ("" if known else "open a new terminal window and type: ")
                    + "callback dashboard --open")
        if v["state"] in ("finished", "later") or v["state"] == "wait":
            out("\n" + as_text(v, "some_help"))
            return 0
        if tried.get(s.key, 0) >= 2:
            out(f"\nThis step did not work twice: {ck.problem}\nRun callback repair, then callback next --guide.")
            return 1
        tried[s.key] = tried.get(s.key, 0) + 1
        try:
            if s.key == "essentials":
                out(f"\nStep {number(s)} of {len(STAGES)}: {s.title}.")
                if run(["essentials"]) != 0:
                    return 1
            elif s.key == "timer" and ck.kind == "ask":
                out(f"\nStep {number(s)} of {len(STAGES)}: {s.title}.\n{ck.say}")
                got = ask("Type yes, a time such as 8:30, or later: ").strip().lower()
                m = re.fullmatch(r"(\d{1,2})(?::(\d\d))?\s*(am|pm)?", got)
                if got in ("y", "yes") or m:
                    args = ["schedule", "install", "--yes"]
                    if m:
                        h = int(m.group(1)) % 12 + (12 if m.group(3) == "pm" else 0) if m.group(3) else int(m.group(1))
                        args += ["--hour", str(h), "--minute", m.group(2) or "0"]
                    run(args)
                else:
                    out(postpone("timer"))
            elif ck.kind == "command" and ck.command.startswith("callback "):
                out(f"\nStep {number(s)} of {len(STAGES)}: {s.title}, {_mins(ck.minutes or s.minutes)}.\n{ck.say}")
                got = ask("Press Enter to start, or type later: ").strip().lower()
                if got.startswith("l") and s.can_wait:
                    out(postpone(s.key))
                elif got and not got.startswith("y"):
                    out("OK. When you are ready: callback next --guide")
                    return 0
                else:
                    run(ck.command.split()[1:])
            else:
                out(f"\nStep {number(s)} of {len(STAGES)}: {s.title}.\n{ck.problem} {ck.say if ck.kind == 'person' else ''}".rstrip())
                if ck.kind == "ask":
                    out("This part is a conversation, so it works best with an AI tool that can use files on this computer "
                        "(Claude Code, Codex, Gemini CLI or Cursor).")
                    out(f"Open the folder {paths.ROOT} in it and type: start")
                if ck.kind == "person" and ck.command:
                    out(f"After that: {ck.command}")
                return 0
        except (EOFError, KeyboardInterrupt):
            out("\nStopped. To carry on: callback next --guide")
            return 0


def command(a, run: Callable[[list[str]], int], out=print) -> int:
    for key, on in ((a.later, True), (a.now, False)):
        if key:
            said = postpone(key, on)
            if a.json:
                out(json.dumps({"said": said}))
                if said.startswith(("No step", '"')) and on:
                    return 1
            else:
                out(said + "\n")
            if key not in BY_KEY or (on and not BY_KEY[key].can_wait):
                return 1
            if a.json:
                return 0
    if a.guide:
        return guide(run, out=out)
    c = Context()
    v = look(c)
    if a.json:
        out(json.dumps(as_json(v), indent=1, ensure_ascii=False))
    elif a.hook:
        out(hook_text(v))
    else:
        out(as_text(v, a.level or c.level, full=a.all))
    return 0


def add_arguments(p) -> None:
    p.add_argument("--json", action="store_true", help="for the AI tool: the one action, the questions and every step's state")
    p.add_argument("--all", action="store_true", help="show the whole list of steps")
    p.add_argument("--guide", action="store_true", help="do the steps here in the terminal, one after another")
    p.add_argument("--later", metavar="STEP", help="postpone a step that can wait: " + ", ".join(s.key for s in STAGES if s.can_wait))
    p.add_argument("--now", metavar="STEP", help="bring a postponed step back")
    p.add_argument("--level", choices=["step_by_step", "some_help", "just_do_it"], help="how much explanation (default: your guidance level)")
    p.add_argument("--hook", action="store_true", help="short text for an AI tool when a session starts")
