"""How Callback talks in the terminal: one table style, the guided setup, the capability card, the permission
table, the open-items list behind `status`, and plain error messages that end in the exact fix.

Everything here is pure (inputs in, text out) so it is easy to test and the same text can go to the dashboard.
"""
from __future__ import annotations

import json
import os
import platform
import shutil
from datetime import date, timedelta
from pathlib import Path

LEVELS = ("step_by_step", "some_help", "just_do_it")


def level(value: str | None) -> str:
    v = str(value or "").strip().lower().replace(" ", "_").replace("-", "_")
    return v if v in LEVELS else "some_help"


# ---------------------------------------------------------------- tables

def cell(v, width: int = 80) -> str:
    if v is None:
        return ""
    if isinstance(v, (list, tuple)):
        v = "; ".join(str(x) for x in v)
    s = " ".join(str(v).split()).replace("|", "/")
    return s if len(s) <= width else s[: width - 3].rstrip() + "..."


def table(headers: list[str], rows: list, empty: str = "", width: int = 80) -> str:
    """A Markdown table (reads fine as plain text too). rows are lists, or dicts keyed by header."""
    if not rows:
        return empty
    out = ["| " + " | ".join(headers) + " |", "|" + "|".join("---" for _ in headers) + "|"]
    for r in rows:
        vals = [r.get(h, "") for h in headers] if isinstance(r, dict) else list(r)
        out.append("| " + " | ".join(cell(v, width) for v in vals) + " |")
    return "\n".join(out)


def cols_table(rows: list[dict], cols: list[tuple[str, str]], empty: str = "", width: int = 80) -> str:
    """table() from dicts with (header, key) pairs."""
    return table([h for h, _ in cols], [[r.get(k) for _, k in cols] for r in rows], empty, width)


# ---------------------------------------------------------------- guided setup

# (key, title, command, minutes, what it does in plain words)
SETUP = [
    ("folder", "Make your folder", "python3 -m callback init", 1,
     "Creates me/, the private folder that holds your answers, record and tracker. It never goes online."),
    ("doctor", "Check this computer", "python3 -m callback doctor", 1,
     "Shows what works here (PDF maker, browser, job boards) and the one-line fix for anything missing."),
    ("onboard", "Answer the setup questions", "type /onboard in your AI tool", 45,
     "Your goal, places, work history and standard answers, one short block at a time. You can stop and come back."),
    ("sources", "See your job sources", "python3 -m callback sources", 2,
     "Lists the job boards and government sites for your countries, and the ones to check yourself."),
    ("search", "Run the first search", "python3 -m callback search", 5,
     "Reads every source for your titles and places and saves what it finds."),
    ("score", "Score and pick", "python3 -m callback score", 1,
     "Rates each opening against what you said matters and picks the ones worth applying to."),
    ("tailor", "Make your first application pack", "python3 -m callback tailor <#>", 3,
     "A resume and cover letter for one role, checked line by line against your record and tested for applicant systems."),
    ("track", "Send it and track it", "python3 -m callback track update <#> --status submitted", 2,
     "You press Submit on the employer's site; this records it so follow-ups come due on time."),
    ("rhythm", "Set your daily rhythm", "python3 -m callback dashboard, then: python3 -m callback schedule", 2,
     "Your dashboard page, and an optional daily timer that searches and scores while you are away."),
]


def setup_state(me: Path, prof=None, rows: list[dict] | None = None) -> dict[str, bool]:
    """Which setup steps are done, judged only from files that exist."""
    me = Path(me)
    runs = me / "runs"
    prog = getattr(prof, "progress", None) or {}
    answers = getattr(prof, "answers", None) or {}
    places = answers.get("places") or {}
    rows = rows or []
    packs = me / "packs"
    st = {
        "folder": (me / "progress.md").is_file(),
        "doctor": (me / "doctor.json").is_file(),
        "onboard": str(prog.get("onboarding_finished", "")).lower() in ("yes", "true"),
        "sources": bool(places.get("countries")),
        "search": runs.is_dir() and any(runs.glob("*/raw.json")),
        "score": runs.is_dir() and any(runs.glob("*/selected.json")),
        "tailor": packs.is_dir() and any(p.is_dir() and any(p.iterdir()) for p in packs.iterdir()),
        "track": any(r.get("status") in ("submitted", "confirmed", "replied", "interview", "offer", "accepted", "rejected")
                     for r in rows),
        "rhythm": (me / "dashboard.html").is_file(),
    }
    chain = ["search", "score", "tailor", "track"]  # a later step done means the earlier ones were done too
    for i, k in enumerate(chain):
        if any(st[later] for later in chain[i + 1:]):
            st[k] = True
    return st


def setup_guide(state: dict[str, bool], guidance: str = "some_help", onboarding_next: str = "") -> str:
    """Step N of 9 with time estimates. Step by step: only the current step, explained. Some help: the full list.
    Just do it: the remaining commands, one line each."""
    guidance = level(guidance)
    n = len(SETUP)
    todo = [i for i, s in enumerate(SETUP) if not state.get(s[0])]
    if not todo:
        return "Setup is done (9 of 9). Each day: python3 -m callback daily, or type /daily in your AI tool."
    i = todo[0]
    key, title, cmd, mins, what = SETUP[i]
    left = sum(SETUP[j][3] for j in todo)
    done = n - len(todo)
    if key == "onboard" and onboarding_next:
        what += f" You are at {onboarding_next}."
    head = f"Step {i + 1} of {n}: {title}, about {mins} minute{'s' if mins != 1 else ''} (about {left} minute{'s' if left != 1 else ''} of setup left)."
    if guidance == "step_by_step":
        nxt = SETUP[todo[1]][1] if len(todo) > 1 else "you are done"
        return "\n".join([head, "", what, "", f"Type this: {cmd}", "", f"After that: {nxt}.",
                          f"Done so far: {done} of {n} steps."])
    if guidance == "just_do_it":
        return "\n".join([f"Setup {done}/{n} done, ~{left} min left. Next:"] +
                         [f"  {j + 1}. {SETUP[j][2]}" for j in todo])
    rows = []
    for j, (k, t, c, m, _) in enumerate(SETUP):
        mark = "done" if state.get(k) else ("next" if j == i else "")
        rows.append([j + 1, t, f"{m} min", mark, "" if state.get(k) else c])
    return "\n".join([head, what, "", table(["Step", "What", "Time", "State", "Command"], rows)])


# ---------------------------------------------------------------- capability card and permissions

PERMISSIONS = [
    ("L0", "Chat", "Record, answers, resumes, cover letters, apply sheets, a tracker", "Nothing to take back"),
    ("L1", "Files", "Keep everything in me/ so nothing is lost between sessions", 'Say "stop using my files"'),
    ("L2", "Web", "Search job boards, research employers, check a posting is still open", 'Say "no web"'),
    ("L3", "Email", "Read job email: confirmations, replies, login codes", 'Remove the inbox setting, or say "no email"'),
    ("L4", "Browser", "Open and fill application forms in a separate browser profile; you press Submit",
     'Close the profile, or say "no browser"'),
    ("L5", "Background", "Daily search on a timer, a morning alert, approved outreach only",
     "python3 -m callback schedule stop"),
]

# lowest permission level per command (Block 0b)
COMMAND_LEVEL = {c: "L0" for c in ("onboard", "help", "status", "record", "score", "tailor", "portfolio", "research",
                                    "answers", "fill", "track", "notify", "outreach", "measure", "daily", "interview",
                                    "replies", "offer", "network", "pace")}
COMMAND_LEVEL.update({"search": "L2", "update": "L1", "inbox": "L3", "schedule": "L5"})
NEEDS = {"L0": None, "L1": "files", "L2": "web", "L3": "email", "L4": "browser", "L5": "timers"}
FALLBACK = {"web": "paste postings into me/pasted/", "email": "paste the email text", "browser": "apply sheets, you fill the form",
            "timers": "run daily by hand", "files": "copy the state pack"}
GROUPS = [("Set up and keep your record", ("onboard", "help", "status", "record", "update")),
          ("Find and choose jobs", ("search", "score", "research", "network")),
          ("Apply", ("tailor", "portfolio", "answers", "fill", "track")),
          ("Follow up", ("inbox", "replies", "outreach", "interview", "offer")),
          ("Keep going", ("daily", "notify", "schedule", "measure", "pace"))]


def granted(perms: dict | None, lvl: str) -> bool | None:
    """True, False, or None when the person has not answered."""
    if lvl == "L0":
        return True
    v = (perms or {}).get(lvl)
    if v is None or str(v).strip() == "":
        return None
    return v is True or str(v).strip().lower() in ("yes", "true", "granted", "y")


def detect_capabilities(env: dict | None = None, find_browser=None, me: Path | None = None) -> dict[str, bool]:
    """What this computer can do for the command-line engine. No network calls."""
    env = os.environ if env is None else env
    if find_browser is None:
        try:
            from .build import find_chrome
            find_browser = find_chrome
        except Exception:  # noqa: BLE001
            find_browser = lambda: None  # noqa: E731
    email = bool(env.get("CALLBACK_GMAIL_TOKEN") or (env.get("CALLBACK_IMAP_HOST") and env.get("CALLBACK_IMAP_USER")))
    if me is not None and (Path(me) / "inbox").is_dir():
        email = True
    timers = platform.system() in ("Darwin", "Windows") or bool(shutil.which("systemctl") or shutil.which("crontab"))
    return {"files": True, "web": True, "run code": True, "email": email, "browser": bool(find_browser()), "timers": timers}


def command_state(cmd: str, caps: dict, perms: dict | None) -> str:
    lvl = COMMAND_LEVEL.get(cmd, "L0")
    need = NEEDS[lvl]
    if need and not caps.get(need):
        return f"off (fallback: {FALLBACK[need]})"
    if granted(perms, lvl):
        return "on"
    return f"needs your yes ({lvl})"


def recommended(caps: dict) -> str:
    top = "L0"
    for lvl in ("L1", "L2", "L3", "L4", "L5"):
        if caps.get(NEEDS[lvl]):
            top = lvl
    return top


def capability_card(caps: dict, perms: dict | None, guidance: str = "some_help", tool: str = "Callback command line") -> str:
    guidance = level(guidance)
    yn = lambda b: "yes" if b else "no"  # noqa: E731
    have = [lvl for lvl in ("L1", "L2", "L3", "L4", "L5") if granted(perms, lvl)]
    top = recommended(caps)
    unlock = next((p[2] for p in PERMISSIONS if p[0] == top), "")
    lines = ["CALLBACK: what I can do here", f"Tool: {tool}",
             "Can do now: " + " · ".join(f"{k} {yn(caps.get(k))}" for k in ("files", "web", "run code", "email", "browser", "timers")),
             f"Permission: {'L0 (chat only)' if not have else 'L0, ' + ', '.join(have)}",
             f"Recommended: {top}, which unlocks {unlock[0].lower() + unlock[1:] if unlock else 'nothing more'}", ""]
    if guidance == "step_by_step":
        lines.append("A permission level is how much you let me do on your behalf. You can change it at any time.")
        for name, cmds in GROUPS:
            states = [command_state(c, caps, perms) for c in cmds]
            on = [f"/{c}" for c, s in zip(cmds, states) if s == "on"]
            ask = [f"/{c}" for c, s in zip(cmds, states) if s.startswith("needs")]
            off = [f"/{c}" for c, s in zip(cmds, states) if s.startswith("off")]
            parts = []
            if on:
                parts.append("ready: " + ", ".join(on))
            if ask:
                parts.append("ready once you say yes: " + ", ".join(ask))
            if off:
                parts.append("not on this computer, I will give you another way: " + ", ".join(off))
            lines.append(f"- {name}: " + "; ".join(parts) + ".")
    elif guidance == "just_do_it":
        for name, cmds in GROUPS:
            lines.append(f"{name}: " + "  ".join(f"/{c} {_short(command_state(c, caps, perms))}" for c in cmds))
    else:
        rows = [[f"/{c}", COMMAND_LEVEL.get(c, "L0"), command_state(c, caps, perms)] for _, cmds in GROUPS for c in cmds]
        lines.append(table(["Command", "Lowest level", "State"], rows))
    lines += ["", "Type /help (or python3 -m callback card) any time to see this again."]
    return "\n".join(lines)


def _short(state: str) -> str:
    if state == "on":
        return "on"
    if state.startswith("needs"):
        return state.split("(")[-1].rstrip(")") + "?"
    return "off"


def permission_table(perms: dict | None, guidance: str = "some_help") -> str:
    guidance = level(guidance)
    word = {True: "yes", False: "no", None: "not asked yet"}
    if guidance == "just_do_it":
        return "Permissions: " + " · ".join(f"{p[0]} {word[granted(perms, p[0])]}" for p in PERMISSIONS)
    if guidance == "step_by_step":
        out = ["Each level lets me do more for you. You can say yes to some and no to others, and take any back."]
        for lvl, name, can, back in PERMISSIONS:
            g = granted(perms, lvl)
            state = {True: "You said yes.", False: "You said no.", None: "You have not decided yet."}[g]
            out.append(f"- {lvl} {name}: {can}. {state}" + (f" To take it back: {back}." if g and lvl != "L0" else ""))
        return "\n".join(out)
    rows = [[f"{lvl} {name}", can, word[granted(perms, lvl)], back] for lvl, name, can, back in PERMISSIONS]
    return table(["Level", "I can then", "Your answer", "How to take it back"], rows)


# ---------------------------------------------------------------- open items (status)

SENT_STATES = ("submitted", "confirmed")
READY_STATES = ("filled", "ready")
FIX_STATES = ("packed",)  # tailor made the pack but the claims or ATS check failed


def _d(s) -> date | None:
    try:
        return date.fromisoformat(str(s)[:10])
    except (TypeError, ValueError):
        return None


def open_items(rows: list[dict], answers: dict | None = None, setup: dict[str, bool] | None = None,
               outreach: list[dict] | None = None, network_due: list[dict] | None = None,
               follow_ups: list[dict] | None = None, killed: bool = False, today: date | None = None,
               onboarding_next: str = "") -> list[dict]:
    """Every open item, each with the exact next step. Ordered: needs you, due, ready, approvals, setup, running."""
    today = today or date.today()
    answers = answers or {}
    items: list[dict] = []

    def add(area, item, step):
        items.append({"Area": area, "Item": item, "Do this": step})

    for r in rows:
        if r.get("status") == "needs_you" or (r.get("needs_you") and r.get("status") not in
                                               ("rejected", "withdrawn", "skipped", "closed", "accepted")):
            add("Needs you", f"#{r.get('id')} {r.get('company')}, {r.get('title')}: {r.get('needs_you') or 'finish the form'}",
                f"answer it, then: python3 -m callback track update {r.get('id')} --status ready")
    for q in answers.get("needs_you") or []:
        add("Needs you", f"Setup answer left blank: {q}", "type /update in your AI tool, or edit me/answers.yaml")
    for r in follow_ups or []:
        add("Due", f"Follow up #{r.get('id')} {r.get('company')}, {r.get('title')} (due {str(r.get('follow_up_at', ''))[:10]})",
            f"python3 -m callback replies draft {r.get('id')}")
    for r in rows:
        if r.get("status") == "interview":
            add("Due", f"Interview #{r.get('id')} {r.get('company')}, {r.get('title')}", f"python3 -m callback interview {r.get('id')}")
        elif r.get("status") == "offer":
            add("Due", f"Offer #{r.get('id')} {r.get('company')}, {r.get('title')}", "python3 -m callback offer <offers.yaml>")
    for r in rows:
        c = _d(r.get("closes_at"))
        if c and today <= c <= today + timedelta(days=3) and r.get("status") in ("found", "shortlisted") + FIX_STATES + READY_STATES:
            add("Due", f"#{r.get('id')} {r.get('company')}, {r.get('title')} closes {c.isoformat()}",
                f"python3 -m callback tailor {r.get('id')}")
    for n in network_due or []:
        add("Due", f"Check in with {n.get('name')} ({n.get('ask_kind') or n.get('ask') or 'referral'})",
            f"python3 -m callback network draft {n.get('id')}")
    for r in rows:
        if r.get("status") in FIX_STATES:
            add("Needs you", f"#{r.get('id')} {r.get('company')}, {r.get('title')}: pack not ready, see packs/{r.get('id')}/claims.md "
                f"and ats.txt", f"fix the lines it names, then: python3 -m callback tailor {r.get('id')}")
    for r in rows:
        if r.get("status") in READY_STATES:
            add("Ready to send", f"#{r.get('id')} {r.get('company')}, {r.get('title')}",
                f"open the posting, press Submit, then: python3 -m callback track update {r.get('id')} --status submitted")
    for o in outreach or []:
        if o.get("status") == "draft":
            add("Approve", f"Draft #{o.get('id')} to {o.get('to')}: {o.get('subject') or o.get('kind')}",
                f"read it, then: python3 -m callback outreach approve {o.get('id')}")
        elif o.get("status") == "approved":
            add("Approve", f"Approved #{o.get('id')} to {o.get('to')} waiting to send", "python3 -m callback outreach send --go")
    unverified = [r for r in rows if r.get("status") == "submitted" and r.get("verified") != "yes"]
    if unverified:
        add("Due", f"{len(unverified)} sent application{'s' if len(unverified) != 1 else ''} with no proof yet",
            "python3 -m callback inbox, or: python3 -m callback track verify <#> --proof ...")
    if setup:
        for i, (k, title, cmd, mins, _) in enumerate(SETUP):
            if not setup.get(k):
                label = f"Step {i + 1} of {len(SETUP)}: {title} (about {mins} min)"
                if k == "onboard" and onboarding_next:
                    label += f", at {onboarding_next}"
                add("Setup", label, cmd)
    if killed:
        add("Running", "Kill switch is ON: timers and outreach are paused", "python3 -m callback schedule start")
    order = ["Needs you", "Due", "Ready to send", "Approve", "Setup", "Running"]
    return sorted(items, key=lambda it: order.index(it["Area"]))


def status_report(items: list[dict], counts: dict, header: str, guidance: str = "some_help") -> str:
    guidance = level(guidance)
    out = [header, ""]
    if counts:
        out.append(table(["Status", "Count"], sorted(counts.items(), key=lambda kv: -kv[1])))
        out.append("")
    if not items:
        out.append("Nothing open. Next: python3 -m callback daily")
        return "\n".join(out)
    out.append(f"Open items: {len(items)}")
    if guidance == "step_by_step":
        first = items[0]
        out += [f"Start here: {first['Item']}", f"Type this: {first['Do this']}", ""]
    out.append(table(["Area", "Item", "Do this"], items, width=110))
    return "\n".join(out)


# ---------------------------------------------------------------- plain errors

def friendly_error(e: BaseException, cmd: str, me: Path | None = None) -> list[str]:
    """What happened and the exact fix. Never a stack trace."""
    me_s = str(me) if me else "me"
    msg = str(e).strip().strip("'\"")
    if isinstance(e, ModuleNotFoundError):
        mod = (e.name or msg).split(".")[0]
        pkg = {"yaml": "pyyaml", "openpyxl": "openpyxl", "weasyprint": "weasyprint", "jobspy": "python-jobspy",
               "pypdf": "pypdf"}.get(mod, mod)
        return [f"'{cmd}' needs the optional package {pkg}, which is not installed.", f"Fix: python3 -m pip install {pkg}",
                "Or skip it: every command has a by-hand route in playbooks/."]
    if isinstance(e, FileNotFoundError):
        f = getattr(e, "filename", None) or msg
        return [f"A file '{cmd}' needs is missing: {f}",
                "Fix: python3 -m callback init   (adds any missing file to me/, never overwrites)"]
    if isinstance(e, PermissionError):
        f = getattr(e, "filename", None) or me_s
        return [f"Callback is not allowed to write {f}.",
                f"Fix: make sure the folder is yours and not read-only: ls -l {Path(str(f)).parent}"]
    if isinstance(e, json.JSONDecodeError):
        return [f"A saved results file is damaged ({msg}).",
                f"Fix: run the step that makes it again (search, then score); old runs live in {me_s}/runs/."]
    if isinstance(e, ValueError) and "not valid YAML" in msg:
        name = msg.split(" ", 1)[0]
        return [msg.split(". Quote", 1)[0] + ".",
                f"Fix: open {me_s}/{name} and check the line named above. Put quotes around any value with ': ', '#' "
                f"or a leading '[' or '{{'. Or compare with templates/{name}."]
    if isinstance(e, ConnectionError) or type(e).__name__ in ("URLError", "TimeoutError", "socket.timeout", "gaierror"):
        return [f"'{cmd}' could not reach the internet ({msg}).",
                "Fix: check your connection and run it again. Offline, paste postings into me/pasted/ and run score."]
    return [f"'{cmd}' stopped: {type(e).__name__}: {msg}",
            "Your files in me/ are unchanged unless a line above said Saved.",
            f"Fix: python3 -m callback doctor shows what is missing. If it keeps happening, follow playbooks/ for '{cmd}' by hand."]
