"""Take Callback out: the timers, the command, the private Python and browser, and, when the installer downloaded
Callback itself, those files too. Your own folder me/ stays unless you ask for it to go.

Only what the installer wrote down is removed (.engine/install.json and .engine/source-files.txt).
"""
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from . import install, paths, schedule


def plan(delete_me: bool = False) -> list[str]:
    i = install.info()
    todo = ["The daily timer, if there is one", 'The "callback" command']
    todo.append(f"The private Python, job scraper, browser and logs ({paths.ENGINE})")
    if i.get("mode") == "download":
        todo.append(f"The Callback files that were downloaded into {paths.ROOT}")
    todo.append("Sign-ins that Callback keeps in the password store, and its entry in your other AI tools, if there are any")
    if delete_me:
        todo.append(f"YOUR OWN FILES: record, answers, applications and tracker ({paths.me_dir()}). This cannot be undone")
    return todo


def _drop_block(profile: Path) -> bool:
    """Remove the PATH lines the installer added to a shell profile, and nothing else."""
    try:
        text = profile.read_text(encoding="utf-8")
    except OSError:
        return False
    a, b = text.find(install.BEGIN), text.find(install.END)
    if a < 0 or b < a:
        return False
    rest = text[:a].removesuffix("\n") + text[b + len(install.END):].removeprefix("\n")
    if rest.strip():
        profile.write_text(rest, encoding="utf-8")
    else:
        profile.unlink()
    return True


def _drop_windows_path(folder: Path) -> None:
    import winreg  # type: ignore[import-not-found]
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment", 0, winreg.KEY_READ | winreg.KEY_WRITE) as k:
        try:
            raw, kind = winreg.QueryValueEx(k, "Path")
        except FileNotFoundError:
            return
        keep = [p for p in raw.split(";") if p and p.rstrip("\\").lower() != str(folder).lower()]
        winreg.SetValueEx(k, "Path", 0, kind, ";".join(keep))


def _inside(p: Path, root: Path) -> bool:
    return root in p.parents


def _source_files(root: Path, listed: list[str]) -> list[Path]:
    out = []
    for name in listed:
        name = name.strip()
        p = root / name
        if not name or name.startswith(("/", "me/", ".engine/")) or ".." in Path(name).parts or not _inside(p, root):
            continue
        out.append(p)
    return out


def _remove_engine(engine: Path, running: Path | None = None) -> str:
    """Windows keeps a running program's files, and this Python lives in there: finish a moment after it exits.
    running: the .cmd file that started this. Windows still has to read its last line, so it goes at the end too."""
    if os.name != "nt":
        shutil.rmtree(engine, ignore_errors=True)
        return "" if not engine.exists() else f"Some files in {engine} could not be removed."
    fd, script = tempfile.mkstemp(suffix=".cmd", prefix="callback-uninstall-")
    with os.fdopen(fd, "w", encoding="mbcs") as f:
        f.write("@echo off\r\nfor /l %%i in (1,1,30) do (\r\n"
                f'  if not exist "{engine}" goto done\r\n  ping -n 2 127.0.0.1 >nul\r\n  rmdir /s /q "{engine}" 2>nul\r\n)\r\n'
                ':done\r\n' + (f'del "{running}" 2>nul\r\nrmdir "{running.parent}" 2>nul\r\n' if running else "") +
                f'rmdir "{engine.parent}" 2>nul\r\ndel "%~f0"\r\n')
    subprocess.Popen(["cmd", "/c", script], cwd=tempfile.gettempdir(), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, creationflags=0x08000000 | 0x00000200)  # no window, own group
    return "The last files are removed a few seconds after this command ends."


def run(delete_me: bool = False) -> list[str]:
    """Do it. Returns plain lines about what happened."""
    i, said = install.info(), []
    root, engine, me = paths.ROOT, paths.ENGINE, paths.me_dir()
    try:
        if schedule.health()["mine"]:
            schedule.remove()
            said.append("The daily timer is off and removed.")
    except Exception as e:  # noqa: BLE001
        said.append(f"The daily timer could not be removed ({e}). Run: callback schedule remove")
    try:
        from . import aitools, connect
        mine = {"email", "alerts", "pending"} & set(connect.load())  # another copy's sign-in is not ours to remove
        said += [x for x in (connect.remove() if mine else []) if "was removed" in x or "end it" in x or x.startswith("Alerts")]
        for t in aitools.found():
            if t["tool"] != "claude-code" and t["added"] and aitools.points_here(t["tool"]):
                said.append(aitools.change(t["tool"], remove=True))
    except Exception as e:  # noqa: BLE001
        said.append(f"A sign-in or an AI tool entry could not be removed ({e}). Run: callback connect --remove")
    shim = Path(i["shim"]) if i.get("shim") else None
    if shim and shim.is_file() and os.name != "nt":
        try:
            text = shim.read_text(encoding="utf-8")
            if install.MARK in text and str(root) in text:  # never another copy's command
                shim.unlink()
                for p in i.get("profiles") or []:
                    _drop_block(Path(p))
                said.append('The "callback" command is removed.')
        except OSError as e:
            said.append(f"The command could not be removed ({e.strerror}): {shim}")
    elif os.name == "nt":
        _drop_windows_path(engine / "bin")
        said.append('The "callback" command is removed.')
    listed: list[str] = []
    if i.get("mode") == "download":
        try:
            listed = (engine / "source-files.txt").read_text(encoding="utf-8").splitlines()
        except OSError:
            said.append(f"The list of downloaded files is gone, so those files were left in {root}.")
    os.chdir(tempfile.gettempdir())
    if delete_me and (me / "record.md").is_file():  # only ever a real me/ folder
        shutil.rmtree(me, ignore_errors=True)
        said.append("Your own files are deleted.")
    running = root / "scripts" / "cb.cmd" if os.name == "nt" and listed else None
    late = _remove_engine(engine, running)
    if listed:
        files = _source_files(root, listed)
        for p in files:
            if p == running:
                continue
            try:
                p.unlink()
            except OSError:
                pass
        folders = {d for p in files for d in p.parents if _inside(d, root)}
        for d in sorted(folders, key=lambda d: -len(d.parts)):
            if d == me or me in d.parents:
                continue
            shutil.rmtree(d / "__pycache__", ignore_errors=True)
            try:
                d.rmdir()  # only when empty
            except OSError:
                pass
        try:
            root.rmdir()
        except OSError:
            pass
    said.append("The private Python, scraper and logs are removed." if not late else late)
    if not delete_me and me.is_dir():
        said.append(f"Your own files are still here: {me}")
    return said


def command(a, out=print) -> int:
    import sys
    if not install.info():
        out("Callback was not installed by its installer here, so there is nothing to take out.")
        return 1
    out("This will be removed:")
    for line in plan(a.delete_my_files):
        out(f"- {line}")
    if not a.delete_my_files:
        out(f"Your own files stay: {paths.me_dir()}")
    if not a.yes:
        if sys.stdin is None or not sys.stdin.isatty():
            out("\nNothing was removed. Once the person says yes: callback uninstall --yes")
            return 1
        try:
            word = "delete my files" if a.delete_my_files else "yes"
            if input(f"\nType \"{word}\" to go on: ").strip().lower() != word:
                out("Nothing was removed.")
                return 1
        except (EOFError, KeyboardInterrupt):
            out("\nNothing was removed.")
            return 1
    out("")
    for line in run(a.delete_my_files):
        out(line)
    return 0


def add_arguments(p) -> None:
    p.add_argument("--yes", action="store_true", help="do it without asking (only after the person said yes)")
    p.add_argument("--delete-my-files", action="store_true", help="also delete me/: record, answers, applications. Cannot be undone")
