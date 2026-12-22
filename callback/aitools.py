"""`callback connect ai`: add Callback's MCP server to the AI tools on this computer.

Claude Code needs nothing: this folder's .mcp.json does it. For the others one entry named "callback" goes into the tool's own
settings file. The change is shown first and made only with --yes; the old file is kept next to it; everything else in the
file stays as it was. A file that cannot be read safely is not touched.
"""
from __future__ import annotations

import json
import os
import platform
import re
import shutil
from datetime import datetime
from pathlib import Path

from . import paths


class ToolFileError(RuntimeError):
    pass


def _home() -> Path:
    return Path.home()


def _desktop_dir() -> Path:
    s = platform.system()
    return (_home() / "Library/Application Support/Claude" if s == "Darwin" else
            Path(os.environ.get("APPDATA") or _home() / "AppData/Roaming") / "Claude" if s == "Windows" else _home() / ".config/Claude")


def places() -> dict[str, dict]:
    codex = Path(os.environ.get("CODEX_HOME") or _home() / ".codex")
    return {"claude-desktop": {"title": "Claude desktop app", "dir": _desktop_dir(), "file": _desktop_dir() / "claude_desktop_config.json", "after": "Quit the Claude app completely and open it again."},
            "codex": {"title": "Codex", "dir": codex, "file": codex / "config.toml", "after": "Start Codex again."},
            "gemini": {"title": "Gemini CLI", "dir": _home() / ".gemini", "file": _home() / ".gemini/settings.json", "after": "Start Gemini CLI again."},
            "cursor": {"title": "Cursor", "dir": _home() / ".cursor", "file": _home() / ".cursor/mcp.json", "after": "In Cursor open Settings, MCP, and check that callback is on."}}


def launcher() -> tuple[str, list[str]]:
    if platform.system() == "Windows":
        return str(paths.ROOT / "scripts" / "cb.cmd"), ["mcp"]
    return str(paths.ROOT / "scripts" / "cb"), ["mcp"]


def entry(tool: str) -> dict:
    cmd, args = launcher()
    e: dict = {"command": cmd, "args": args}
    if tool == "cursor":
        e = {"type": "stdio", **e}
    if tool == "gemini":
        e.update(cwd=str(paths.ROOT), timeout=300000)
    return e


BLOCK = re.compile(r"(?ms)^\[mcp_servers\.callback\][^\n]*\n.*?(?=^\[(?!mcp_servers\.callback[.\]])|\Z)")


def _toml(e: dict) -> str:
    q = json.dumps  # a JSON string is a valid TOML basic string
    return (f"[mcp_servers.callback]\ncommand = {q(e['command'], ensure_ascii=False)}\nargs = {q(e['args'])}\ncwd = {q(str(paths.ROOT), ensure_ascii=False)}\n"
            "startup_timeout_sec = 30\ntool_timeout_sec = 300\n")


def _toml_ok(text: str) -> None:
    try:
        import tomllib
    except ImportError:  # Python 3.9 and 3.10 have no reader: the edit below adds or cuts one whole block at a line start
        return
    try:
        tomllib.loads(text)
    except tomllib.TOMLDecodeError as e:
        raise ToolFileError(f"The file has a mistake in it ({e}), so it was not touched.") from None


def new_text(tool: str, old: str, remove: bool = False) -> str:
    """The whole new file. Raises when the old one cannot be read safely."""
    if tool == "codex":
        _toml_ok(old)
        if '"""' in old or "'''" in old:
            for m in BLOCK.finditer(old):
                if '"""' in m.group(0) or "'''" in m.group(0):
                    raise ToolFileError("The callback entry in this file is unusual, so it was not touched.")
        if re.search(r"(?m)^\s*mcp_servers\s*=", old) or re.search(r'(?m)^\s*\[\s*"?mcp_servers"?\s*\.\s*"callback"\s*\]', old):
            raise ToolFileError("This file lists its servers in an unusual way, so it was not touched. Add the entry by hand.")
        rest = BLOCK.sub("", old)
        text = rest if remove else rest.rstrip("\n") + ("\n\n" if rest.strip() else "") + _toml(entry(tool))
        _toml_ok(text)
        return text
    try:
        d = json.loads(old) if old.strip() else {}
    except ValueError:
        raise ToolFileError("The file is not plain JSON (it may hold comments), so it was not touched. Add the entry by hand.") from None
    if not isinstance(d, dict) or not isinstance(d.get("mcpServers", {}), dict):
        raise ToolFileError("The file does not have the usual form, so it was not touched.")
    if remove:
        d.get("mcpServers", {}).pop("callback", None)
    else:
        d.setdefault("mcpServers", {})["callback"] = entry(tool)
    m = re.search(r"\n([ \t]+)\S", old)
    return json.dumps(d, indent=(m.group(1) if m else 2), ensure_ascii=False) + "\n"


def _read(p: Path) -> str:
    return p.read_text(encoding="utf-8") if p.is_file() else ""


def has(tool: str) -> bool:
    try:
        t = _read(places()[tool]["file"])
        return bool(BLOCK.search(t)) if tool == "codex" else "callback" in (json.loads(t or "{}").get("mcpServers") or {})
    except (OSError, ValueError, AttributeError):
        return False


def points_here(tool: str) -> bool:
    """Is the entry this folder's own, and not another copy's?"""
    t = _read(places()[tool]["file"])
    return json.dumps(launcher()[0], ensure_ascii=False)[1:-1] in t or launcher()[0] in t


def found() -> list[dict]:
    """One row per tool: is it here, is Callback in it."""
    out = [{"tool": "claude-code", "title": "Claude Code", "here": True, "added": (paths.ROOT / ".mcp.json").is_file(), "file": str(paths.ROOT / ".mcp.json")}]
    for k, p in places().items():
        out.append({"tool": k, "title": p["title"], "here": p["dir"].is_dir(), "added": has(k), "file": str(p["file"])})
    return out


def shown(tool: str, remove: bool = False) -> str:
    p = places()[tool]
    e = entry(tool)
    body = _toml(e) if tool == "codex" else json.dumps({"mcpServers": {"callback": e}}, indent=2, ensure_ascii=False)
    return f"{'Take out of' if remove else 'Add to'} {p['file']}:\n\n{body}\n\nEverything else in the file stays. The old file is kept next to it."


def change(tool: str, remove: bool = False) -> str:
    p = places()[tool]
    f = p["file"]
    if not p["dir"].is_dir():
        raise ToolFileError(f"{p['title']} is not on this computer.")
    if f.is_symlink():
        f = f.resolve()
    old = _read(f)
    if remove and not has(tool):
        return f"{p['title']} did not have Callback."
    text = new_text(tool, old, remove)
    keep = ""
    if old:
        b = f.with_name(f"{f.name}.before-callback-{datetime.now():%Y%m%d-%H%M%S}")
        shutil.copy2(f, b)
        keep = f" The old file: {b}."
    mode = f.stat().st_mode if f.exists() else 0o600
    paths.write_whole(f, text)
    try:
        os.chmod(f, mode & 0o777)
    except OSError:
        pass
    if remove == has(tool):
        raise ToolFileError(f"The change to {f} did not hold.{keep}")
    return f"{p['title']}: Callback was {'taken out' if remove else 'added'}.{keep} {p['after']}"
