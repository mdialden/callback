"""Run the daily loop on a timer (level L5), with a kill switch and a log.

    callback schedule plan              # show what would be installed
    callback schedule install --yes     # macOS launchd, Linux systemd user timers or cron, Windows Task Scheduler
    callback schedule remove
    callback schedule stop / start      # kill switch: me/CALLBACK-OFF
    python -m callback.schedule run morning       # what the timer calls (also usable by hand)

Jobs: `morning` (search, score, digest, alert), `evening` (inbox sweep for confirmations and replies, L3) and, only
when the person opts in, `outreach` (sends at most one item from the approved queue; outreach.py enforces caps,
spacing, hours and the kill switch). Every scheduled run checks the kill switch first, runs with
CALLBACK_SCHEDULED=1, and is limited to an allow-list of commands: it never fills forms, submits, accepts terms or
sends anything unapproved.

Missed runs: every timer also gives the runner a chance after the set time (at login on a Mac, every hour with cron,
"as soon as possible" on Windows and systemd). The runner keeps a list of its runs in me/runs/timer.json and works once
per day, so a computer that was asleep or off at 7:00 catches up and never runs twice.
Proof: `install` asks the computer's own timer service for one run straight away. `health` says whether it happened.
"""
from __future__ import annotations

import hashlib
import html
import json
import os
import platform
import re
import shlex
import shutil
import socket
import subprocess
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

from . import paths

PREFIX = os.environ.get("CALLBACK_TIMER_PREFIX") or "com.callback"  # tests use their own name
LABEL = f"{PREFIX}.daily"
LABELS = {"morning": LABEL, "evening": f"{PREFIX}.evening", "outreach": f"{PREFIX}.outreach"}
PROOF_WAIT = 240        # seconds a requested run may take to start
MAX_TRIES = 3           # failed runs tried again for the same day
# The only commands a scheduled run may start. `fill` and anything that submits are never here.
JOB_COMMANDS = {
    "morning": ["daily", "--scheduled"],
    "evening": ["daily", "--scheduled", "--evening"],
    "outreach": ["outreach", "send", "--go"],
}
ALLOWED = {"daily", "inbox", "digest", "notify", "dashboard", "outreach"}
FORBIDDEN_WORDS = {"fill", "submit", "apply", "accept"}
LOG_MAX = 1_000_000


def log_path() -> Path:
    return paths.me("runs", "schedule.log")


def ledger_path() -> Path:
    return paths.me("runs", "timer.json")


def command(root: Path | None = None, job: str = "morning", at: tuple[int, int] | None = None, by: str = "") -> list[str]:
    """What the timer runs: the guarded runner, which then starts the allowed command."""
    cmd = [sys.executable, "-m", "callback.schedule", "run", job]
    if at:
        cmd += ["--at", f"{int(at[0]):02d}:{int(at[1]):02d}"]
    return cmd + (["--by", by] if by else [])


def folder_id() -> str:
    """Written into every timer, so Callback can tell its own timer from one made by another copy or an old place."""
    return "cb" + hashlib.sha256(f"{paths.ROOT}|{paths.me_dir()}".encode()).hexdigest()[:14]


def _timer_env() -> dict[str, str]:
    env = {"CALLBACK_ME": str(paths.me_dir()), "CALLBACK_SCHEDULED": "1", "PYTHONUTF8": "1", "CALLBACK_FOLDER": folder_id(),
           "PLAYWRIGHT_BROWSERS_PATH": str(paths.ENGINE / "browsers")}
    if PREFIX != "com.callback":
        env["CALLBACK_TIMER_PREFIX"] = PREFIX
        env.update({k: os.environ[k] for k in ("HOME", "CALLBACK_SCREEN", "CALLBACK_CHROME") if os.environ.get(k)})  # a test stays in its own home
    env.update({k: os.environ[k] for k in ("CALLBACK_KEYCHAIN", "CALLBACK_SECRETS", "CALLBACK_AI") if os.environ.get(k)})
    return env


def _xml(s) -> str:
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def launchd_plist(hour: int, minute: int, root: Path | None = None, job: str = "morning") -> str:
    root = root or paths.ROOT
    at = (hour, minute) if job == "morning" else None
    args = "".join(f"<string>{_xml(a)}</string>" for a in command(root, job, at, "launchd"))
    env = "".join(f"<key>{k}</key><string>{_xml(v)}</string>" for k, v in _timer_env().items())
    catch_up = "\n  <key>RunAtLoad</key><true/>" if job == "morning" else ""  # at login: run if today's was missed
    log = _xml(log_path())
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>{LABELS[job]}</string>
  <key>ProgramArguments</key><array>{args}</array>
  <key>WorkingDirectory</key><string>{_xml(root)}</string>
  <key>EnvironmentVariables</key><dict>{env}</dict>{catch_up}
  <key>StartCalendarInterval</key><dict><key>Hour</key><integer>{int(hour)}</integer><key>Minute</key><integer>{int(minute)}</integer></dict>
  <key>StandardOutPath</key><string>{log}</string><key>StandardErrorPath</key><string>{log}</string>
  <key>ProcessType</key><string>Background</string>
</dict></plist>
"""


def cron_line(hour: int, minute: int, root: Path | None = None, job: str = "morning") -> str:
    # the morning job knocks every hour from its set time on; the runner works once a day
    hours = f"{int(hour)}-23" if job == "morning" and int(hour) < 23 else str(int(hour))
    return f"{int(minute)} {hours} * * * {_cron_command((hour, minute), root, job)}  # {LABELS[job]}"


def _cron_command(at: tuple[int, int], root: Path | None = None, job: str = "morning") -> str:
    root = root or paths.ROOT
    cmd = " ".join(shlex.quote(a) for a in command(root, job, at if job == "morning" else None, "cron"))
    env = " ".join(f"{k}={shlex.quote(v)}" for k, v in _timer_env().items())
    return f"cd {shlex.quote(str(root))} && {env} {cmd} >> {shlex.quote(str(log_path()))} 2>&1".replace("%", "\\%")


def systemd_units(hour: int, minute: int, root: Path | None = None, job: str = "morning") -> dict:
    """{service, timer} text for a systemd user timer."""
    root = root or paths.ROOT
    cmd = " ".join(shlex.quote(a) for a in command(root, job, (hour, minute) if job == "morning" else None, "systemd"))
    env = "\n".join(f'Environment="{k}={_unit(v, shell=False)}"' for k, v in _timer_env().items())
    service = f"""[Unit]
Description=Callback {job} run

[Service]
Type=oneshot
WorkingDirectory={str(root).replace('%', '%%')}
{env}
ExecStart=/bin/sh -c "{_unit(cmd + ' >> ' + shlex.quote(str(log_path())) + ' 2>&1')}"
"""
    timer = f"""[Unit]
Description=Callback {job} timer

[Timer]
OnCalendar=*-*-* {int(hour):02d}:{int(minute):02d}:00
Persistent=true

[Install]
WantedBy=timers.target
"""
    return {"service": service, "timer": timer}


def _unit(s, shell: bool = True) -> str:
    """Escape for a quoted systemd value: % and backslash and quote always, $ only in ExecStart."""
    out = str(s).replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%")
    return out.replace("$", "$$") if shell else out


def _unit_name(job: str) -> str:
    return LABELS[job].replace("com.", "").replace(".", "-")


def task_file(job: str = "morning") -> Path:
    return paths.ENGINE / f"{LABELS[job]}.xml"


def task_xml(hour: int, minute: int, root: Path | None = None, job: str = "morning") -> str:
    """A Windows task: runs as this person without a password or a window, on battery too, and catches up when missed."""
    root = root or paths.ROOT
    exe = command(root, job, (hour, minute) if job == "morning" else None, "schtasks")
    quiet = Path(exe[0]).with_name("pythonw.exe")
    prog = str(quiet) if quiet.exists() else exe[0]
    env = " ".join(["-X", "utf8"] + exe[1:] + ["--me", subprocess.list2cmdline([str(paths.me_dir())])])
    day = date_today()
    return f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo><Description>Callback {job} run: searches for jobs. Remove with: callback schedule remove ({folder_id()})</Description></RegistrationInfo>
  <Triggers><CalendarTrigger><StartBoundary>{day}T{int(hour):02d}:{int(minute):02d}:00</StartBoundary><Enabled>true</Enabled>
    <ScheduleByDay><DaysInterval>1</DaysInterval></ScheduleByDay></CalendarTrigger></Triggers>
  <Principals><Principal id="Author"><LogonType>InteractiveToken</LogonType><RunLevel>LeastPrivilege</RunLevel></Principal></Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <StartWhenAvailable>{'true' if job != 'outreach' else 'false'}</StartWhenAvailable>
    <ExecutionTimeLimit>PT2H</ExecutionTimeLimit>
    <Enabled>true</Enabled>
  </Settings>
  <Actions Context="Author"><Exec>
    <Command>{_xml(prog)}</Command>
    <Arguments>{_xml(env)}</Arguments>
    <WorkingDirectory>{_xml(root)}</WorkingDirectory>
  </Exec></Actions>
</Task>
"""


def date_today() -> str:
    return datetime.now().date().isoformat()


def schtasks_args(hour: int, minute: int, root: Path | None = None, job: str = "morning") -> list[str]:
    return ["schtasks", "/Create", "/F", "/TN", LABELS[job], "/XML", str(task_file(job))]


def detect_kind(osname: str | None = None, which=shutil.which, runner=subprocess.run) -> str:
    osname = osname or platform.system()
    if osname == "Darwin":
        return "launchd"
    if osname == "Windows":
        return "schtasks"
    if which("systemctl"):
        try:
            if runner(["systemctl", "--user", "show-environment"], capture_output=True).returncode == 0:
                return "systemd"
        except Exception:  # noqa: BLE001
            pass
    return "cron"


def _jobs(hour: int, minute: int, evening: tuple[int, int] | None, outreach: tuple[int, int] | None) -> list[tuple[str, int, int]]:
    jobs = [("morning", hour, minute)]
    if evening:
        jobs.append(("evening", evening[0], evening[1]))
    if outreach:
        jobs.append(("outreach", outreach[0], outreach[1]))
    for _, h, m in jobs:
        if not (0 <= int(h) <= 23 and 0 <= int(m) <= 59):
            raise ValueError(f"not a time of day: {h}:{m}")
    return jobs


def plan(hour: int = 7, minute: int = 0, evening: tuple[int, int] | None = None, outreach: tuple[int, int] | None = None,
         kind: str | None = None, home: Path | None = None) -> dict:
    """What install would do. Keys: os, kind, path (first file), files [{path, content}], commands, content (all text)."""
    kind = kind or detect_kind()
    home = home or Path.home()
    files, cmds = [], []
    for job, h, m in _jobs(hour, minute, evening, outreach):
        if kind == "launchd":
            files.append({"path": str(home / "Library" / "LaunchAgents" / f"{LABELS[job]}.plist"), "content": launchd_plist(h, m, job=job)})
        elif kind == "systemd":
            u = systemd_units(h, m, job=job)
            d = home / ".config" / "systemd" / "user"
            files += [{"path": str(d / f"{_unit_name(job)}.service"), "content": u["service"]},
                      {"path": str(d / f"{_unit_name(job)}.timer"), "content": u["timer"]}]
        elif kind == "schtasks":
            files.append({"path": str(task_file(job)), "content": task_xml(h, m, job=job), "encoding": "utf-16"})
            cmds.append(schtasks_args(h, m, job=job))
        else:
            cmds.append(["crontab", cron_line(h, m, job=job)])
    names = {"launchd": "macOS", "schtasks": "Windows", "systemd": "Linux", "cron": "Linux or Unix"}
    content = "\n".join(f"# {f['path']}\n{f['content']}" for f in files) + "\n".join(
        (c[1] if c[0] == "crontab" else subprocess.list2cmdline(c)) for c in cmds)
    return {"os": names.get(kind, platform.system()), "kind": kind, "path": files[0]["path"] if files else None, "at": [int(hour), int(minute)],
            "files": files, "commands": cmds, "content": content}


def explain(p: dict, guidance: str = "some_help") -> str:
    """Plain words about what will run, at the person's guidance level."""
    jobs = ", ".join(sorted({c for c in ("morning", "evening", "outreach") if c in p["content"]})) or "morning"
    if guidance == "just_do_it":
        return f"{p['kind']}: {jobs}. Kill switch: {paths.kill_switch()}."
    text = (f"Your computer will run Callback by itself every day ({jobs}). It searches, scores, reads job email if you "
            f"connected it, drafts follow-ups, prepares documents for the best roles and writes a briefing; in the evening it looks for "
            f"replies again. It never fills forms, never presses Submit and "
            f"never sends anything you did not approve. To pause everything, say: stop everything "
            f"(it makes the file {paths.kill_switch()}). Each run writes a line to {log_path()}.")
    if guidance == "step_by_step":
        text += (" If your computer is asleep or off at that time, the run happens when you next use it. It must be on and "
                 "awake for a few minutes. A Mac may show a small note that a background item was added: that is this timer.")
    return text


def _run(runner, args, **kw):
    return runner(args, capture_output=True, text=True, **kw)


def install(hour: int = 7, minute: int = 0, evening: tuple[int, int] | None = None, outreach: tuple[int, int] | None = None,
            kind: str | None = None, home: Path | None = None, runner=subprocess.run) -> str:
    p = plan(hour, minute, evening, outreach, kind, home)
    log_path().parent.mkdir(parents=True, exist_ok=True)
    for f in p["files"]:
        Path(f["path"]).parent.mkdir(parents=True, exist_ok=True)
        Path(f["path"]).write_text(f["content"], encoding=f.get("encoding", "utf-8"))
    if p["kind"] == "launchd":
        for f in p["files"]:
            _run(runner, ["launchctl", "unload", f["path"]])
            r = _run(runner, ["launchctl", "load", f["path"]])
            if getattr(r, "returncode", 0) != 0:
                return f"Wrote {f['path']} but launchctl could not load it: {(r.stderr or '').strip()[:200]}"
    elif p["kind"] == "systemd":
        _run(runner, ["systemctl", "--user", "daemon-reload"])
        for f in p["files"]:
            if f["path"].endswith(".timer"):
                r = _run(runner, ["systemctl", "--user", "enable", "--now", Path(f["path"]).name])
                if getattr(r, "returncode", 0) != 0:
                    return f"systemd refused it: {(r.stderr or '').strip()[:200]}"
    elif p["kind"] == "schtasks":
        for c in p["commands"]:
            r = _run(runner, c)
            if getattr(r, "returncode", 0) != 0:
                return f"Task Scheduler refused it: {(r.stderr or '').strip()[:200]}"
    else:
        if runner is subprocess.run and not shutil.which("crontab"):
            return NO_TIMER
        cur = _run(runner, ["crontab", "-l"]).stdout or ""
        lines = [l for l in cur.splitlines() if not any(lab in l for lab in LABELS.values())]
        lines += [c[1] for c in p["commands"]]
        r = runner(["crontab", "-"], input="\n".join(lines) + "\n", text=True, capture_output=True)
        if getattr(r, "returncode", 0) != 0:
            return f"crontab refused it: {(r.stderr or '').strip()[:200]}"
    when = ", ".join(f"{j} {h:02d}:{m:02d}" for j, h, m in _jobs(hour, minute, evening, outreach))
    return f"Installed ({p['kind']}): {when} every day. Log: {log_path()}. To pause it, the person says: stop everything."


NO_TIMER = "This computer has no timer service (cron or systemd), so nothing was installed. Run callback daily yourself each day."


def remove(kind: str | None = None, home: Path | None = None, runner=subprocess.run) -> str:
    kind = kind or detect_kind()
    home = home or Path.home()
    if kind == "launchd":
        for lab in LABELS.values():
            f = home / "Library" / "LaunchAgents" / f"{lab}.plist"
            if f.exists():
                _run(runner, ["launchctl", "unload", str(f)])
                f.unlink()
    elif kind == "systemd":
        d = home / ".config" / "systemd" / "user"
        for job in LABELS:
            n = _unit_name(job)
            _run(runner, ["systemctl", "--user", "disable", "--now", f"{n}.timer"])
            for ext in (".service", ".timer"):
                if (d / f"{n}{ext}").exists():
                    (d / f"{n}{ext}").unlink()
        _run(runner, ["systemctl", "--user", "daemon-reload"])
    elif kind == "schtasks":
        for lab in LABELS.values():
            _run(runner, ["schtasks", "/Delete", "/F", "/TN", lab])
        for job in LABELS:
            task_file(job).unlink(missing_ok=True)
    elif runner is subprocess.run and not shutil.which("crontab"):
        pass
    else:
        cur = _run(runner, ["crontab", "-l"]).stdout or ""
        keep = [l for l in cur.splitlines() if not any(lab in l for lab in LABELS.values())]
        runner(["crontab", "-"], input="\n".join(keep) + ("\n" if keep else ""), text=True, capture_output=True)
    request_path().unlink(missing_ok=True)
    paths.me("receipts", "timer.json").unlink(missing_ok=True)
    return "Removed the daily timers. Nothing will run by itself now."


# ---------------------------------------------------------------- proof: one real run by the computer's timer service

def request_path() -> Path:
    return paths.me("runs", "timer-proof.json")


def request() -> dict:
    try:
        return json.loads(request_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def want_proof(kind: str | None = None) -> None:
    """Note that the next start by the timer service must do a real run whatever the hour. Written before the timer goes
    in, because a Mac starts the job the moment it is installed."""
    request_path().parent.mkdir(parents=True, exist_ok=True)
    request_path().write_text(json.dumps({"at": datetime.now().isoformat(timespec="seconds"), "kind": kind or detect_kind(),
                                          "taken": False}), encoding="utf-8")


def ask_for_proof(kind: str | None = None, runner=subprocess.run) -> str:
    """Ask the timer service, not this program, to do one run now. Returns "" or what went wrong."""
    kind = kind or detect_kind()
    at = datetime.now()
    if kind == "launchd":
        r = _run(runner, ["launchctl", "start", LABEL])
    elif kind == "systemd":
        r = _run(runner, ["systemctl", "--user", "start", "--no-block", f"{_unit_name('morning')}.service"])
    elif kind == "schtasks":
        r = _run(runner, ["schtasks", "/Run", "/TN", LABEL])
    else:  # cron cannot be asked for a run now: add a line for two minutes from now, removed once it has run
        cur = _run(runner, ["crontab", "-l"]).stdout or ""
        when = at + timedelta(minutes=2 if at.second > 40 else 1)
        lines = [l for l in cur.splitlines() if f"{LABEL}.proof" not in l]
        lines.append(f"{when.minute} {when.hour} {when.day} {when.month} * {_cron_command((when.hour, when.minute))}  # {LABEL}.proof")
        r = runner(["crontab", "-"], input="\n".join(lines) + "\n", text=True, capture_output=True)
    return "" if getattr(r, "returncode", 0) == 0 else (getattr(r, "stderr", "") or "the timer service said no").strip()[:200]


def _registered(kind: str, home: Path, runner) -> str:
    """What the timer service itself has for the morning job. '' when it has nothing."""
    try:
        if kind == "launchd":
            f = home / "Library" / "LaunchAgents" / f"{LABEL}.plist"
            r = _run(runner, ["launchctl", "list", LABEL])
            return f.read_text(encoding="utf-8") if r.returncode == 0 and f.is_file() else ""
        if kind == "systemd":
            f = home / ".config" / "systemd" / "user" / f"{_unit_name('morning')}.service"
            r = _run(runner, ["systemctl", "--user", "is-enabled", f"{_unit_name('morning')}.timer"])
            return f.read_text(encoding="utf-8") if r.returncode == 0 and f.is_file() else ""
        if kind == "schtasks":
            r = _run(runner, ["schtasks", "/Query", "/TN", LABEL, "/XML"])
            return (r.stdout or "") if r.returncode == 0 else ""
        out = _run(runner, ["crontab", "-l"]).stdout or ""
        return "\n".join(l for l in out.splitlines() if l.endswith(f"# {LABEL}"))
    except OSError:
        return ""


def _set_time(text: str) -> tuple[int, int] | None:
    m = re.search(r"--at(?:</?string>|\W)+(\d\d):(\d\d)", text)
    return (int(m.group(1)), int(m.group(2))) if m else None


def _folder_of(text: str) -> str:
    """The Callback folder a timer points at, read back from the timer itself."""
    m = re.search(r"<key>WorkingDirectory</key><string>(.*?)</string>|<WorkingDirectory>(.*?)</WorkingDirectory>", text)
    if m:
        return html.unescape(m.group(1) or m.group(2) or "")
    m = re.search(r"^WorkingDirectory=(.+)$", text, re.M)
    if m:
        return m.group(1).replace("%%", "%")
    m = re.search(r"\* cd (.+?) && ", text)
    try:
        return shlex.split(m.group(1).replace("\\%", "%"))[0] if m else ""
    except (ValueError, IndexError):
        return ""


def health(kind: str | None = None, home: Path | None = None, runner=subprocess.run, now: datetime | None = None) -> dict:
    """Is the daily timer real? state: none | moved | other | waiting | running | ok | failed | silent | off."""
    kind, home, now = kind or detect_kind(), home or Path.home(), now or datetime.now()
    text = _registered(kind, home, runner)
    got = {"kind": kind, "registered": bool(text), "mine": False, "folder": _folder_of(text), "at": _set_time(text), "state": "none", "last": None, "detail": ""}
    if not text:
        return got
    got["mine"] = folder_id() in text
    if not got["mine"]:
        alive = got["folder"] and (Path(got["folder"]) / "callback" / "__init__.py").is_file() and Path(got["folder"]) != paths.ROOT
        got.update(state="other" if alive else "moved",
                   detail=f"another Callback folder uses it: {got['folder']}" if alive else "it points at the place this folder was before")
        return got
    runs = [r for r in ledger() if r.get("job") == "morning" and r.get("by") == kind]
    req = request()
    asked = _when(req.get("at"))
    since = [r for r in runs if not asked or (_when(r.get("start")) or now) >= asked - timedelta(seconds=2)]
    last = since[-1] if since else None
    got["last"] = last
    good = [r for r in since if r.get("exit") == 0 and r.get("openings")]
    bad_row = 0  # one evening without internet does not make a proven timer a broken one; three bad runs in a row do
    for r in reversed(since):
        if r in good:
            break
        bad_row += 1 if r.get("end") else 0
    if paths.is_killed():
        got.update(state="off", detail="the stop switch is on")
    elif not last:
        waited = (now - asked).total_seconds() if asked else PROOF_WAIT + 1
        got.update(state="waiting" if waited < PROOF_WAIT else "silent",
                   detail="the first run is about to start" if waited < PROOF_WAIT else "the computer's timer never started Callback")
    elif not last.get("end") and not good:
        old = (now - (_when(last.get("start")) or now)).total_seconds() > 2 * 3600
        got.update(state="failed" if old else "running", detail="the run did not finish" if old else "a run is going now")
    elif good and bad_row < 3:
        got.update(state="ok", detail=f"ran {str(good[-1]['start'])[:16].replace('T', ' ')} and found {good[-1]['openings']} openings"
                   + (f"; the last run failed: {last.get('why') or 'code ' + str(last.get('exit'))}" if bad_row else ""))
    else:
        got.update(state="failed", detail=last.get("why") or f"the run ended with code {last.get('exit')}")
    return got


def protected_folder(root: Path | None = None, osname: str | None = None) -> str:
    """macOS does not let background programs open Desktop, Documents, Downloads or Apple's online drive. The folder's name, or ''."""
    if (osname or platform.system()) != "Darwin":
        return ""
    try:
        rel = (root or paths.ROOT).resolve().relative_to(Path.home().resolve())
    except ValueError:
        return ""
    top = rel.parts[0] if rel.parts else ""
    if top in ("Desktop", "Documents", "Downloads"):
        return top
    return "Apple's online drive" if rel.parts[:2] == ("Library", "Mobile Documents") else ""


# ---------------------------------------------------------------- kill switch and log

def stop(reason: str = "") -> str:
    p = paths.kill_switch()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text((reason or "stopped by the person") + f"\n{datetime.now().isoformat(timespec='seconds')}\n")
    log("kill switch on" + (f": {reason}" if reason else ""))
    return f"Stopped. Nothing scheduled will run, and no outreach will send, until the person wants it back (callback schedule start). The switch is a file: {p}."


def start() -> str:
    p = paths.kill_switch()
    if p.exists():
        p.unlink()
    log("kill switch off")
    return "Started again. The kill switch is off."


def log(line: str) -> None:
    p = log_path()
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        if p.exists() and p.stat().st_size > LOG_MAX:
            p.replace(p.with_suffix(".log.1"))
        with p.open("a", encoding="utf-8") as f:
            f.write(f"{datetime.now().isoformat(timespec='seconds')} {line}\n")
    except OSError:
        pass


def tail(n: int = 20) -> list[str]:
    p = log_path()
    return p.read_text(encoding="utf-8", errors="replace").splitlines()[-n:] if p.exists() else []


def status(kind: str | None = None, home: Path | None = None, runner=subprocess.run) -> dict:
    kind, home = kind or detect_kind(), home or Path.home()
    if kind == "launchd":
        have = [lab for lab in LABELS.values() if (home / "Library" / "LaunchAgents" / f"{lab}.plist").exists()]
    elif kind == "systemd":
        have = [_unit_name(j) for j in LABELS if (home / ".config" / "systemd" / "user" / f"{_unit_name(j)}.timer").exists()]
    else:
        try:
            if kind == "schtasks":
                have = [lab for lab in LABELS.values() if _run(runner, ["schtasks", "/Query", "/TN", lab]).returncode == 0]
            else:
                text = _run(runner, ["crontab", "-l"]).stdout or ""
                have = [lab for lab in LABELS.values() if re.search(rf"# {re.escape(lab)}$", text, re.M)]
        except OSError:
            have = []
    return {"kind": kind, "installed": have, "kill_switch": paths.is_killed(), "log": str(log_path()), "last": tail(10)}



# ---------------------------------------------------------------- the guarded runner

def job_args(job: str) -> list[str]:
    if job not in JOB_COMMANDS:
        raise ValueError(f"unknown job {job!r}; use one of {', '.join(JOB_COMMANDS)}")
    args = list(JOB_COMMANDS[job])
    if args[0] not in ALLOWED or FORBIDDEN_WORDS & set(args):
        raise ValueError(f"{args[0]} is not allowed in a scheduled run")
    return args


def ledger() -> list[dict]:
    try:
        got = json.loads(ledger_path().read_text(encoding="utf-8"))
        return got if isinstance(got, list) else []
    except (OSError, ValueError):
        return []


def _write_ledger(row: dict) -> None:
    rows = [r for r in ledger() if r.get("start") != row["start"] or r.get("job") != row["job"]] + [row]
    try:
        ledger_path().parent.mkdir(parents=True, exist_ok=True)
        tmp = ledger_path().with_suffix(".tmp")
        tmp.write_text(json.dumps(rows[-60:], indent=1), encoding="utf-8")
        tmp.replace(ledger_path())
    except OSError:
        pass


def _when(s) -> datetime | None:
    try:
        return datetime.fromisoformat(str(s))
    except ValueError:
        return None


def is_due(job: str, at: tuple[int, int], now: datetime | None = None, rows: list[dict] | None = None) -> tuple[bool, str]:
    """Has the latest set time gone by without a good run? One rule for on-time, late, login and hourly starts."""
    now = now or datetime.now()
    slot = now.replace(hour=at[0], minute=at[1], second=0, microsecond=0)
    if slot > now:
        slot -= timedelta(days=1)
    done = [r for r in (ledger() if rows is None else rows) if r.get("job") == job and (_when(r.get("start")) or slot) >= slot
            and _when(r.get("start"))]
    if any(r.get("exit") == 0 for r in done):
        return False, "already ran for this day"
    if any(not r.get("end") and now - _when(r["start"]) < timedelta(minutes=70) for r in done):
        return False, "a run is going now"
    if len(done) >= MAX_TRIES:
        return False, f"tried {len(done)} times for this day"
    return True, ""


def online(tries: int = 60, gap: float = 10.0) -> bool:
    """A computer that just woke up is often not on the network yet: wait up to ten minutes."""
    for n in range(tries):
        for host in ("github.com", "www.indeed.com", "www.linkedin.com"):
            try:
                socket.create_connection((host, 443), timeout=5).close()
                return True
            except OSError:
                continue
        if n + 1 < tries:
            time.sleep(gap)
    return False


def _started_by(by: str, env: dict | None = None) -> str:
    """Trust "the timer started me" only when the timer service left its mark. Typing the command by hand does not count."""
    env = os.environ if env is None else env
    if by == "launchd" and env.get("XPC_SERVICE_NAME") != LABEL:
        return "hand"
    if by == "systemd" and not env.get("INVOCATION_ID"):
        return "hand"
    if by in ("cron", "schtasks") and sys.stdin is not None and sys.stdin.isatty():
        return "hand"
    return by or "hand"


def _openings_since(t0: datetime) -> int:
    base = paths.me("runs")
    for f in sorted(base.glob("*/raw.json"), reverse=True)[:2] if base.is_dir() else []:
        try:
            if f.stat().st_mtime >= t0.timestamp() - 2:
                return len(json.loads(f.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            continue
    return 0


def run(job: str, runner=subprocess.run, timeout: int = 3600, at: tuple[int, int] | None = None, by: str = "") -> int:
    """Run one scheduled job: kill switch first, once a day when `at` is given, allow-listed command, CALLBACK_SCHEDULED=1,
    a line in the log and a row in the run list."""
    if paths.is_killed():
        log(f"{job}: skipped, kill switch is on")
        return 0
    try:
        args = job_args(job)
    except ValueError as e:
        log(f"{job}: refused, {e}")
        return 2
    by = _started_by(by) if runner is subprocess.run else by
    req = request()
    proof = job == "morning" and bool(req) and not req.get("taken")
    if at and not proof:
        due, why = is_due(job, at)
        if not due:
            if by != "cron":  # cron knocks every hour; no need to write that down
                log(f"{job}: nothing to do, {why}")
            return 0
    if proof:
        request_path().write_text(json.dumps({**req, "taken": True}), encoding="utf-8")
    env = {**os.environ, "CALLBACK_SCHEDULED": "1", "CALLBACK_ME": str(paths.me_dir()), "PYTHONUTF8": "1"}
    t0 = datetime.now()
    row = {"job": job, "by": by, "start": t0.isoformat(timespec="seconds"), "end": None, "exit": None, "proof": proof}
    _write_ledger(row)
    log(f"{job}: start ({' '.join(args)})")
    why = ""
    if runner is subprocess.run and not online():
        code, why = 75, "this computer was not on the internet"
        log(f"{job}: stopped, {why}")
    else:
        extra = {"creationflags": 0x08000000} if os.name == "nt" else {}  # no window on Windows
        try:
            r = runner([sys.executable, "-m", "callback", *args], cwd=str(paths.ROOT), env=env, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=timeout, **extra)
            code = r.returncode
            for line in ((r.stdout or "") + (r.stderr or "")).splitlines()[-40:]:
                log(f"{job}:   {line[:300]}")
        except subprocess.TimeoutExpired:
            code, why = 124, f"it was stopped after {timeout // 60} minutes"
            log(f"{job}: stopped after {timeout}s")
    secs = int((datetime.now() - t0).total_seconds())
    n = _openings_since(t0) if job == "morning" else 0
    if job == "morning" and code == 0 and not n and runner is subprocess.run:
        why = "it ran but found no openings"
    _write_ledger({**row, "end": datetime.now().isoformat(timespec="seconds"), "exit": code, "seconds": secs, "openings": n, "why": why})
    log(f"{job}: end, exit {code}, {secs}s")
    if by == "cron" and proof:
        _drop_proof_line()
    if code != 0:
        try:
            from . import briefing, notify, profile
            if str(briefing.unread().get("at") or "") >= t0.isoformat(timespec="seconds"):
                return code  # the briefing of this very run was announced, and says what did not work
            ch = notify.working_channels(profile.load(paths.me_dir()).answers)
            notify.send("Callback: a scheduled run failed", f"The {job} run ended with code {code}. See {log_path()}.", ch, urgent=True)
        except Exception:  # noqa: BLE001
            pass
    return code


def _drop_proof_line(runner=subprocess.run) -> None:
    try:
        cur = _run(runner, ["crontab", "-l"]).stdout or ""
        keep = [l for l in cur.splitlines() if f"{LABEL}.proof" not in l]
        runner(["crontab", "-"], input="\n".join(keep) + "\n", text=True, capture_output=True)
    except OSError:
        pass


def is_scheduled() -> bool:
    """True inside a scheduled run. Code that fills forms or sends must refuse when this is true."""
    return os.environ.get("CALLBACK_SCHEDULED") == "1"


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["run"] and len(argv) >= 2:
        opts = dict(zip(argv[2::2], argv[3::2]))
        if opts.get("--me"):  # Windows tasks cannot carry settings, so they pass the folder here
            os.environ["CALLBACK_ME"] = opts["--me"]
            os.environ["CALLBACK_SCHEDULED"] = "1"
        at = None
        if re.fullmatch(r"\d\d:\d\d", opts.get("--at", "")):
            at = (int(opts["--at"][:2]), int(opts["--at"][3:]))
        return run(argv[1], at=at, by=opts.get("--by", ""))
    if argv[:1] == ["status"]:
        s = status()
        print(f"{s['kind']}: installed {', '.join(s['installed']) or 'nothing'}; kill switch {'ON' if s['kill_switch'] else 'off'}")
        print("\n".join(s["last"]))
        return 0
    print("usage: python -m callback.schedule run morning|evening|outreach [--at HH:MM] [--by NAME]  |  status")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
