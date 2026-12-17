"""Where things live. The person's own folder is `me/` (gitignored) unless CALLBACK_ME points elsewhere."""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def me_dir() -> Path:
    env = os.environ.get("CALLBACK_ME")
    return Path(env).expanduser().resolve() if env else ROOT / "me"


def me(*parts: str) -> Path:
    return me_dir().joinpath(*parts)


def kill_switch() -> Path:
    return me("CALLBACK-OFF")


def is_killed() -> bool:
    return kill_switch().exists()
