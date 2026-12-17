"""Run the daily loop on a timer (level L5), with a kill switch.

    python -m callback schedule plan            # show what would be installed
    python -m callback schedule install --yes    # write and load it (macOS launchd, Linux cron, Windows Task Scheduler)
    python -m callback schedule remove
    python -m callback stop / start              # kill switch: me/CALLBACK-OFF

Every scheduled run checks the kill switch first and never submits, sends or ticks anything.
"""
from __future__ import annotations

import platform
import shlex
import subprocess
import sys
from pathlib import Path

from . import paths

LABEL = "com.callback.daily"


def command(root: Path | None = None) -> list[str]:
    root = root or paths.ROOT
    return [sys.executable, "-m", "callback", "daily", "--scheduled"]


def launchd_plist(hour: int, minute: int, root: Path | None = None) -> str:
    root = root or paths.ROOT
    args = "".join(f"<string>{a}</string>" for a in command(root))
    log = paths.me("runs", "schedule.log")
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>{LABEL}</string>
  <key>ProgramArguments</key><array>{args}</array>
  <key>WorkingDirectory</key><string>{root}</string>
  <key>EnvironmentVariables</key><dict><key>CALLBACK_ME</key><string>{paths.me_dir()}</string></dict>
  <key>StartCalendarInterval</key><dict><key>Hour</key><integer>{hour}</integer><key>Minute</key><integer>{minute}</integer></dict>
  <key>StandardOutPath</key><string>{log}</string><key>StandardErrorPath</key><string>{log}</string>
</dict></plist>
"""


def cron_line(hour: int, minute: int, root: Path | None = None) -> str:
    root = root or paths.ROOT
    cmd = " ".join(shlex.quote(a) for a in command(root))
    return f"{minute} {hour} * * * cd {shlex.quote(str(root))} && CALLBACK_ME={shlex.quote(str(paths.me_dir()))} {cmd} >> {shlex.quote(str(paths.me('runs', 'schedule.log')))} 2>&1  # {LABEL}"


def schtasks_args(hour: int, minute: int, root: Path | None = None) -> list[str]:
    root = root or paths.ROOT
    tr = f'cmd /c "cd /d {root} && {" ".join(command(root))}"'
    return ["schtasks", "/Create", "/F", "/SC", "DAILY", "/TN", LABEL, "/TR", tr, "/ST", f"{hour:02d}:{minute:02d}"]


def plan(hour: int = 7, minute: int = 0) -> dict:
    osname = platform.system()
    if osname == "Darwin":
        path = Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"
        return {"os": "macOS", "kind": "launchd", "path": str(path), "content": launchd_plist(hour, minute)}
    if osname == "Windows":
        return {"os": "Windows", "kind": "schtasks", "content": " ".join(schtasks_args(hour, minute))}
    return {"os": osname, "kind": "cron", "content": cron_line(hour, minute)}


def install(hour: int = 7, minute: int = 0) -> str:
    p = plan(hour, minute)
    paths.me("runs").mkdir(parents=True, exist_ok=True)
    if p["kind"] == "launchd":
        Path(p["path"]).parent.mkdir(parents=True, exist_ok=True)
        Path(p["path"]).write_text(p["content"])
        subprocess.run(["launchctl", "unload", p["path"]], capture_output=True)
        subprocess.run(["launchctl", "load", p["path"]], check=True, capture_output=True)
        return f"Installed: runs every day at {hour:02d}:{minute:02d} ({p['path']})."
    if p["kind"] == "schtasks":
        subprocess.run(schtasks_args(hour, minute), check=True, capture_output=True)
        return f"Installed in Task Scheduler as {LABEL}, daily at {hour:02d}:{minute:02d}."
    cur = subprocess.run(["crontab", "-l"], capture_output=True, text=True).stdout
    lines = [l for l in cur.splitlines() if LABEL not in l] + [p["content"]]
    subprocess.run(["crontab", "-"], input="\n".join(lines) + "\n", text=True, check=True)
    return f"Installed in crontab, daily at {hour:02d}:{minute:02d}."


def remove() -> str:
    p = plan()
    if p["kind"] == "launchd":
        if Path(p["path"]).exists():
            subprocess.run(["launchctl", "unload", p["path"]], capture_output=True)
            Path(p["path"]).unlink()
        return "Removed the daily timer."
    if p["kind"] == "schtasks":
        subprocess.run(["schtasks", "/Delete", "/F", "/TN", LABEL], capture_output=True)
        return "Removed the daily timer."
    cur = subprocess.run(["crontab", "-l"], capture_output=True, text=True).stdout
    subprocess.run(["crontab", "-"], input="\n".join(l for l in cur.splitlines() if LABEL not in l) + "\n", text=True)
    return "Removed the daily timer."


def stop(reason: str = "") -> str:
    p = paths.kill_switch()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(reason or "stopped by the person\n")
    return f"Stopped. Nothing scheduled will run, and no outreach will send, until you type /schedule start (file: {p})."


def start() -> str:
    p = paths.kill_switch()
    if p.exists():
        p.unlink()
    return "Started again. The kill switch is off."
