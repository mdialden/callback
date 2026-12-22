"""The automatic morning and the evening sweep. Each part runs by itself with its own time limit, so one broken part never
stops the rest. The stop switch is checked before every part. Nothing here fills a form, submits or sends to an employer.

    morning()  search, score, email, documents, drafts, briefing, alert
    evening()  email, drafts, briefing, alert only when somebody needs an answer

The result of each part is in me/runs/<date>/morning.json; the briefing says in plain words what did not work.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from datetime import datetime

from . import paths

LIMITS = {"search": 1500, "score": 240, "email": 300, "documents": 600, "drafts": 300, "briefing": 240}  # seconds; 53 minutes at the very most
AI_CALLS = 4
FIX = {"email": "tell me: connect my email", "search": "tell me: repair Callback", "documents": "tell me which job, and I make them with you"}
LOCK_OLD = 2 * 3600


def _file():
    d = paths.me("runs", datetime.now().strftime("%Y-%m-%d"))
    d.mkdir(parents=True, exist_ok=True)
    return d


def lock(name: str = "run") -> bool:
    """One automatic run at a time. A lock left by a run that was stopped (a new time for the timer, a restart) does not count."""
    p = paths.me("runs", f"{name}.lock")
    p.parent.mkdir(parents=True, exist_ok=True)
    try:
        pid = p.read_text().strip()
        old = time.time() - p.stat().st_mtime
        if old > LOCK_OLD or (paths.alive(int(pid)) is False if pid.isdigit() else old > 60):
            p.unlink()
    except OSError:
        pass
    try:
        with os.fdopen(os.open(p, os.O_CREAT | os.O_EXCL | os.O_WRONLY), "w") as f:
            f.write(str(os.getpid()))
        return True
    except FileExistsError:
        return False


def unlock(name: str = "run") -> None:
    paths.me("runs", f"{name}.lock").unlink(missing_ok=True)


def _child(args: list[str], limit: float, env: dict, runner=subprocess.run) -> tuple[int, str]:
    extra = {"creationflags": 0x08000000} if os.name == "nt" else {}
    try:
        r = runner([sys.executable, "-m", "callback", *args], cwd=str(paths.ROOT), env=env, capture_output=True, text=True, encoding="utf-8",
                   errors="replace", timeout=limit, stdin=subprocess.DEVNULL, **extra)
        return r.returncode, (r.stdout or "") + (r.stderr or "")
    except subprocess.TimeoutExpired:
        return 124, f"it took longer than {int(limit // 60)} minutes and was stopped"
    except OSError as e:
        return 1, type(e).__name__


def _plan(kind: str, source: str, packs: int, opts: list[str]) -> list[tuple[str, list[list[str]]]]:
    mail = [("email", [["inbox", "--sweep"]])] if source else []
    tail = [("drafts", [["briefing", "drafts"]]), ("briefing", [["briefing", "write"]])]
    if kind == "evening":
        return [*mail, *tail]
    return [("search", [["search", "--quiet", *opts]]), ("score", [["score"]]), *mail,
            *([("documents", [["briefing", "documents", "--top", str(packs)]])] if packs else []), *tail]


def run(kind: str = "morning", prof=None, packs: int = 3, opts: list[str] | None = None, runner=subprocess.run, say=print, notify_with=None) -> int:
    from . import briefing, notify, profile
    prof = prof or profile.load(paths.me_dir())
    if paths.is_killed():
        say("Stopped: the kill switch is on.")
        return 0
    if not lock():
        say("Another automatic run is going. This one stops.")
        return 0
    f = _file() / f"{kind}.json"
    prefs = prof.answers.get("preferences") or {}
    l3 = str((prof.answers.get("permissions") or {}).get("L3") or "").lower()
    source = prefs.get("inbox_source") if l3 not in ("no", "false") else ""
    if source == "files" and not any(paths.me("inbox").glob("*.*")):
        source = ""
    budget = paths.me("runs", "ai-calls.txt")
    budget.write_text(str(AI_CALLS))
    env = {**os.environ, "CALLBACK_SCHEDULED": "1", "CALLBACK_ME": str(paths.me_dir()), "PYTHONUTF8": "1", "CALLBACK_AI_BUDGET": str(budget),
           "CALLBACK_PARTS": str(f)}
    parts: dict = {}
    if kind == "morning" and not source and l3 not in ("no", "false"):
        parts["email"] = {"state": "off", "why": "not connected"}

    def note():
        paths.write_whole(f, json.dumps({"kind": kind, "at": datetime.now().isoformat(timespec="seconds"), "parts": parts}, indent=1))

    try:
        for name, cmds in _plan(kind, source, packs, opts or []):
            if paths.is_killed():
                parts[name] = {"state": "skipped", "why": "the stop switch was turned on during the run"}
                note()
                break
            if name in ("score", "documents") and parts.get("search", {}).get("state") == "failed":
                parts[name] = {"state": "off", "why": "the search did not work"}
                note()
                continue
            if name == "documents" and not has_history(prof):
                parts[name] = {"state": "off", "why": "there is no work history to write from yet"}
                note()
                continue
            t0 = time.time()
            code, text = _child(cmds[0], LIMITS[name], env, runner)
            lines = [x.strip() for x in text.splitlines() if x.strip()]
            for ln in lines[-6:]:
                say(f"{name}: {ln[:240]}")
            parts[name] = {"state": "ok" if code == 0 else "failed", "seconds": int(time.time() - t0), "code": code}
            if code:
                parts[name].update(why=(lines[-1] if lines else f"it ended with code {code}")[:240], fix=FIX.get(name, ""))
            note()
        if parts.get("briefing", {}).get("state") == "failed":  # last resort: the plain version, here, without AI
            try:
                _write(prof, parts, use_ai=False)
            except Exception as e:  # noqa: BLE001
                say(f"briefing: {type(e).__name__}")
        fresh = briefing.unread()
        n = fresh.get("counts") or {}
        if fresh and not paths.is_killed() and (kind == "morning" or _new_reply(f)):
            title = "Callback: your briefing is ready" if kind == "morning" else "Callback: an employer wrote back"
            (notify_with or notify.send)(title, briefing.alert_text(n), notify.working_channels(prof.answers), quiet=prefs.get("quiet_hours"),
                                         urgent=kind == "evening")
    finally:
        unlock()
        budget.unlink(missing_ok=True)
    if kind == "evening":
        return 1 if parts.get("email", {}).get("state") == "failed" else 0
    return 0 if parts.get("search", {}).get("state") == "ok" and parts.get("score", {}).get("state") == "ok" else 1


def has_history(prof) -> bool:
    """Is there anything true to write a resume from? A new person has only the empty form."""
    r = prof.record
    return any(j.employer and "<" not in j.employer and j.title for j in r.jobs) or any(s.get("skill") for s in r.skills)


def _new_reply(f) -> bool:
    """Did this very run bring a reply that needs an answer? The email part leaves the number behind."""
    try:
        return int(json.loads((f.parent / "sweep.json").read_text())["need_you"]) > 0
    except (OSError, ValueError, KeyError, TypeError):
        return False


def _follow_days(prof) -> int:
    try:
        return int((prof.answers.get("preferences") or {}).get("follow_up_days") or 7)
    except ValueError:
        return 7


def _write(prof, parts: dict, use_ai: bool = True) -> dict:
    from . import briefing, dashboard
    from .tracker import open_tracker
    rows = open_tracker(prof.answers.get("tracker")).rows()
    return briefing.write(prof, rows, dashboard.latest_matches(rows), parts, use_ai, follow_days=_follow_days(prof))


def cmd_briefing(a, prof, out, tailor) -> int:
    from . import briefing, dashboard, drafts, inbox
    from .tracker import open_tracker
    if a.action == "show":
        p = briefing.latest()
        if not p:
            out("No briefing yet. Make one now: callback briefing write")
            return 1
        if p != briefing.path_for():
            out(f"This is from {p.stem}. Nothing newer was made. To make today's: callback briefing write\n")
        out(p.read_text(encoding="utf-8"))
        briefing.mark_read()
        return 0
    if a.action == "drafts":
        rows = open_tracker(prof.answers.get("tracker")).rows()
        new = drafts.make(rows, inbox.saved_mail(), prof, _follow_days(prof), use_ai=not a.no_ai)
        for d in new:
            out(f"- {d['kind'].replace('_', ' ')} to {d['company']} ({d['title']}): " + (f"draft {d['outreach']}, sends only after your yes" if d.get("outreach") else d.get("file", "")) + f" [{d['by']}]")
        out(f"{len(new)} new drafts, {len(drafts.pending())} waiting for you. Nothing was sent.")
        return 0
    if a.action == "documents":
        bad = done = 0
        rows = {str(r["id"]): r for r in open_tracker(prof.answers.get("tracker")).rows()}
        for j in dashboard.latest_matches()[: a.top]:
            r = rows.get(str(j.get("id"))) or {}
            if not r or r.get("status") not in ("found", "shortlisted"):
                continue
            try:
                code = tailor(str(j["id"]))
            except Exception as e:  # noqa: BLE001
                code = 1
                out(f"#{j['id']}: {type(e).__name__}")
            done, bad = done + (code == 0), bad + (code not in (0, 2))
        out(f"Documents ready for {done} new {'role' if done == 1 else 'roles'}" + (f"; {bad} could not be made" if bad else "") + ".")
        return 1 if bad and not done else 0
    parts = {}
    try:
        now = paths.Path(os.environ["CALLBACK_PARTS"])
        for p in (now.with_name("morning.json"), now):  # the evening keeps what the morning found broken, unless it works now
            if p.is_file():
                parts.update(json.loads(p.read_text(encoding="utf-8"))["parts"])
    except (KeyError, OSError, ValueError):
        pass
    got = _write(prof, parts, use_ai=not a.no_ai)
    out(f"Briefing: {got['path']} ({got['ai']})")
    return 0
