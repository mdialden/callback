"""Where things live. The person's own folder is `me/` (gitignored) unless CALLBACK_ME points elsewhere."""
from __future__ import annotations

import contextlib
import os
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ENGINE = ROOT / ".engine"  # the private Python, packages, browser and logs made by install.sh or install.ps1


def installer() -> str:
    """The command that installs or repairs Callback from inside its folder."""
    return "powershell -ExecutionPolicy Bypass -File install.ps1" if os.name == "nt" else "sh install.sh"


def me_dir() -> Path:
    env = os.environ.get("CALLBACK_ME")
    return Path(env).expanduser().resolve() if env else ROOT / "me"


def me(*parts: str) -> Path:
    return me_dir().joinpath(*parts)


def kill_switch() -> Path:
    return me("CALLBACK-OFF")


def is_killed() -> bool:
    return kill_switch().exists()


def write_whole(p: Path, text: str) -> None:
    """Replace a file in one go, so that someone reading it meanwhile (the page, `callback next`) never sees half of it."""
    tmp = p.with_name(f".{p.name}.{os.getpid()}")
    tmp.write_text(text, encoding="utf-8")
    for _ in range(20):
        try:
            os.replace(tmp, p)
            return
        except PermissionError:  # Windows: a reader has it open for a moment
            time.sleep(0.05)
    tmp.unlink(missing_ok=True)
    p.write_text(text, encoding="utf-8")


def alive(pid: int) -> bool:
    """Is this program still running?"""
    if os.name == "nt":
        r = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True, stdin=subprocess.DEVNULL)
        return str(pid) in (r.stdout or "")
    with contextlib.suppress(OSError):  # our own finished child would stay a zombie
        os.waitpid(pid, os.WNOHANG)
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False
