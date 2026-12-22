"""Where things live. The person's own folder is `me/` (gitignored) unless CALLBACK_ME points elsewhere."""
from __future__ import annotations

import os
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
