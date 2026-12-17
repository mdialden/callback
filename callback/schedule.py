"""Run the daily loop on a timer (level L5), with a kill switch and a log.

    python -m callback schedule plan              # show what would be installed
    python -m callback schedule install --yes     # macOS launchd, Linux systemd user timers or cron, Windows Task Scheduler
    python -m callback schedule remove
    python -m callback schedule stop / start      # kill switch: me/CALLBACK-OFF
    python -m callback.schedule run morning       # what the timer calls (also usable by hand)

Jobs: `morning` (search, score, digest, alert), `evening` (inbox sweep for confirmations and replies, L3) and, only
when the person opts in, `outreach` (sends at most one item from the approved queue; outreach.py enforces caps,
spacing, hours and the kill switch). Every scheduled run checks the kill switch first, runs with
CALLBACK_SCHEDULED=1, and is limited to an allow-list of commands: it never fills forms, submits, accepts terms or
sends anything unapproved.
"""
from __future__ import annotations

import os
import platform
import shlex
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from . import paths

LABEL = "com.callback.daily"
LABELS = {"morning": LABEL, "evening": "com.callback.evening", "outreach": "com.callback.outreach"}
# The only commands a scheduled run may start. `fill` and anything that submits are never here.
JOB_COMMANDS = {
    "morning": ["daily", "--scheduled"],
    "evening": ["inbox", "--source", "{inbox_source}"],
    "outreach": ["outreach", "send", "--go"],
}
ALLOWED = {"daily", "inbox", "digest", "notify", "dashboard", "outreach"}
FORBIDDEN_WORDS = {"fill", "submit", "apply", "accept"}
LOG_MAX = 1_000_000


def log_path() -> Path:
    return paths.me("runs", "schedule.log")


def command(root: Path | None = None, job: str = "morning") -> list[str]:
    """What the timer runs: the guarded runner, which then starts the allowed command."""
    return [sys.executable, "-m", "callback.schedule", "run", job]


def _xml(s) -> str:
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def launchd_plist(hour: int, minute: int, root: Path | None = None, job: str = "morning") -> str:
    root = root or paths.ROOT
    args = "".join(f"<string>{_xml(a)}</string>" for a in command(root, job))
    log = _xml(log_path())
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>{LABELS[job]}</string>
  <key>ProgramArguments</key><array>{args}</array>
  <key>WorkingDirectory</key><string>{_xml(root)}</string>
  <key>EnvironmentVariables</key><dict><key>CALLBACK_ME</key><string>{_xml(paths.me_dir())}</string><key>CALLBACK_SCHEDULED</key><string>1</string></dict>
  <key>StartCalendarInterval</key><dict><key>Hour</key><integer>{int(hour)}</integer><key>Minute</key><integer>{int(minute)}</integer></dict>
  <key>StandardOutPath</key><string>{log}</string><key>StandardErrorPath</key><string>{log}</string>
  <key>ProcessType</key><string>Background</string>
</dict></plist>
"""


def cron_line(hour: int, minute: int, root: Path | None = None, job: str = "morning") -> str:
    root = root or paths.ROOT
    cmd = " ".join(shlex.quote(a) for a in command(root, job))
    return (f"{int(minute)} {int(hour)} * * * cd {shlex.quote(str(root))} && CALLBACK_ME={shlex.quote(str(paths.me_dir()))} "
            f"CALLBACK_SCHEDULED=1 {cmd} >> {shlex.quote(str(log_path()))} 2>&1  # {LABELS[job]}")


def systemd_units(hour: int, minute: int, root: Path | None = None, job: str = "morning") -> dict:
    """{service, timer} text for a systemd user timer."""
    root = root or paths.ROOT
    cmd = " ".join(shlex.quote(a) for a in command(root, job))
    service = f"""[Unit]
Description=Callback {job} run

[Service]
Type=oneshot
WorkingDirectory={root}
Environment=CALLBACK_ME={paths.me_dir()}
Environment=CALLBACK_SCHEDULED=1
ExecStart=/bin/sh -c {shlex.quote(cmd + ' >> ' + shlex.quote(str(log_path())) + ' 2>&1')}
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


def _unit_name(job: str) -> str:
    return LABELS[job].replace("com.", "").replace(".", "-")


def schtasks_args(hour: int, minute: int, root: Path | None = None, job: str = "morning") -> list[str]:
    root = root or paths.ROOT
    exe = command(root, job)
    tr = f'cmd /c "cd /d "{root}" && set CALLBACK_SCHEDULED=1 && "{exe[0]}" {" ".join(exe[1:])} >> "{log_path()}" 2>&1"'
    return ["schtasks", "/Create", "/F", "/SC", "DAILY", "/TN", LABELS[job], "/TR", tr, "/ST", f"{int(hour):02d}:{int(minute):02d}"]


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
            cmds.append(schtasks_args(h, m, job=job))
        else:
            cmds.append(["crontab", cron_line(h, m, job=job)])
    names = {"launchd": "macOS", "schtasks": "Windows", "systemd": "Linux", "cron": "Linux or Unix"}
    content = "\n".join(f"# {f['path']}\n{f['content']}" for f in files) + "\n".join(
        (c[1] if c[0] == "crontab" else subprocess.list2cmdline(c)) for c in cmds)
    return {"os": names.get(kind, platform.system()), "kind": kind, "path": files[0]["path"] if files else None,
            "files": files, "commands": cmds, "content": content}


def explain(p: dict, guidance: str = "some_help") -> str:
    """Plain words about what will run, at the person's guidance level."""
    jobs = ", ".join(sorted({c for c in ("morning", "evening", "outreach") if c in p["content"]})) or "morning"
    if guidance == "just_do_it":
        return f"{p['kind']}: {jobs}. Kill switch: {paths.kill_switch()}."
    text = (f"Your computer will run Callback by itself every day ({jobs}). It searches, scores and writes your digest; "
            f"in the evening it reads job email if you turned that on. It never fills forms, never presses Submit and "
            f"never sends anything you did not approve. To pause everything, say /schedule stop "
            f"(it makes the file {paths.kill_switch()}). Each run writes a line to {log_path()}.")
    if guidance == "step_by_step":
        text += (" Your computer must be on and awake at that time; if it is asleep, the run happens the next time it "
                 "wakes (macOS and Linux timers) or is skipped (cron, Windows).")
    return text


def _run(runner, args, **kw):
    return runner(args, capture_output=True, text=True, **kw)


def install(hour: int = 7, minute: int = 0, evening: tuple[int, int] | None = None, outreach: tuple[int, int] | None = None,
            kind: str | None = None, home: Path | None = None, runner=subprocess.run) -> str:
    p = plan(hour, minute, evening, outreach, kind, home)
    log_path().parent.mkdir(parents=True, exist_ok=True)
    for f in p["files"]:
        Path(f["path"]).parent.mkdir(parents=True, exist_ok=True)
        Path(f["path"]).write_text(f["content"], encoding="utf-8")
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
                _run(runner, ["systemctl", "--user", "enable", "--now", Path(f["path"]).name])
    elif p["kind"] == "schtasks":
        for c in p["commands"]:
            r = _run(runner, c)
            if getattr(r, "returncode", 0) != 0:
                return f"Task Scheduler refused it: {(r.stderr or '').strip()[:200]}"
    else:
        cur = _run(runner, ["crontab", "-l"]).stdout or ""
        lines = [l for l in cur.splitlines() if not any(lab in l for lab in LABELS.values())]
        lines += [c[1] for c in p["commands"]]
        r = runner(["crontab", "-"], input="\n".join(lines) + "\n", text=True, capture_output=True)
        if getattr(r, "returncode", 0) != 0:
            return f"crontab refused it: {(r.stderr or '').strip()[:200]}"
    when = ", ".join(f"{j} {h:02d}:{m:02d}" for j, h, m in _jobs(hour, minute, evening, outreach))
    return f"Installed ({p['kind']}): {when} every day. Log: {log_path()}. Pause any time with /schedule stop."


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
    else:
        cur = _run(runner, ["crontab", "-l"]).stdout or ""
        keep = [l for l in cur.splitlines() if not any(lab in l for lab in LABELS.values())]
        runner(["crontab", "-"], input="\n".join(keep) + ("\n" if keep else ""), text=True, capture_output=True)
    return "Removed the daily timers. Nothing will run by itself now."


# ---------------------------------------------------------------- kill switch and log

def stop(reason: str = "") -> str:
    p = paths.kill_switch()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text((reason or "stopped by the person") + f"\n{datetime.now().isoformat(timespec='seconds')}\n")
    log("kill switch on" + (f": {reason}" if reason else ""))
    return f"Stopped. Nothing scheduled will run, and no outreach will send, until you type /schedule start (file: {p})."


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


def status(kind: str | None = None, home: Path | None = None) -> dict:
    kind = kind or detect_kind()
    home = home or Path.home()
    installed = []
    if kind == "launchd":
        installed = [lab for lab in LABELS.values() if (home / "Library" / "LaunchAgents" / f"{lab}.plist").exists()]
    elif kind == "systemd":
        installed = [lab for j, lab in LABELS.items() if (home / ".config" / "systemd" / "user" / f"{_unit_name(j)}.timer").exists()]
    return {"kind": kind, "installed": installed, "kill_switch": paths.is_killed(), "log": str(log_path()), "last": tail(5)}


# ---------------------------------------------------------------- the guarded runner

def job_args(job: str, env: dict | None = None) -> list[str]:
    env = env if env is not None else os.environ
    if job not in JOB_COMMANDS:
        raise ValueError(f"unknown job {job!r}; use one of {', '.join(JOB_COMMANDS)}")
    src = env.get("CALLBACK_INBOX_SOURCE", "files")
    if src not in ("files", "imap", "gmail"):
        src = "files"
    args = [a.replace("{inbox_source}", src) for a in JOB_COMMANDS[job]]
    if args[0] not in ALLOWED or FORBIDDEN_WORDS & set(args):
        raise ValueError(f"{args[0]} is not allowed in a scheduled run")
    return args


def run(job: str, runner=subprocess.run, timeout: int = 3600) -> int:
    """Run one scheduled job: kill switch first, allow-listed command, CALLBACK_SCHEDULED=1, a line in the log."""
    if paths.is_killed():
        log(f"{job}: skipped, kill switch is on")
        return 0
    try:
        args = job_args(job)
    except ValueError as e:
        log(f"{job}: refused, {e}")
        return 2
    env = {**os.environ, "CALLBACK_SCHEDULED": "1", "CALLBACK_ME": str(paths.me_dir())}
    t0 = datetime.now()
    log(f"{job}: start ({' '.join(args)})")
    try:
        r = runner([sys.executable, "-m", "callback", *args], cwd=str(paths.ROOT), env=env, capture_output=True, text=True,
                   timeout=timeout)
        code = r.returncode
        for line in ((r.stdout or "") + (r.stderr or "")).splitlines()[-40:]:
            log(f"{job}:   {line[:300]}")
    except subprocess.TimeoutExpired:
        code = 124
        log(f"{job}: stopped after {timeout}s")
    secs = int((datetime.now() - t0).total_seconds())
    log(f"{job}: end, exit {code}, {secs}s")
    if code != 0:
        try:
            from . import notify, profile
            ch = notify.channels_from(profile.load(paths.me_dir()).answers)
            notify.send("Callback: a scheduled run failed", f"The {job} run ended with code {code}. See {log_path()}.", ch, urgent=True)
        except Exception:  # noqa: BLE001
            pass
    return code


def is_scheduled() -> bool:
    """True inside a scheduled run. Code that fills forms or sends must refuse when this is true."""
    return os.environ.get("CALLBACK_SCHEDULED") == "1"


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if len(argv) == 2 and argv[0] == "run":
        return run(argv[1])
    if argv[:1] == ["status"]:
        s = status()
        print(f"{s['kind']}: installed {', '.join(s['installed']) or 'nothing'}; kill switch {'ON' if s['kill_switch'] else 'off'}")
        print("\n".join(s["last"]))
        return 0
    print("usage: python -m callback.schedule run morning|evening|outreach  |  status")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
