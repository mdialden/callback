"""What install.sh and install.ps1 made, whether each part really works, and how to take it all out again.

    python -m callback.install browser            # print the browser Callback will use, or nothing
    python -m callback.install record ...         # called by the installers: make me/, note what was installed
    python -m callback.install verify [--quiet]   # test every part; exit 1 when a needed part fails

Every check here does the thing it checks: it imports the scraper, writes a file, starts the command, prints a page.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from . import __version__, paths

BEGIN, END = "# >>> callback >>>", "# <<< callback <<<"
MARK = "Callback launcher"
ME_FILES = ("record.md", "answers.yaml", "policy.yaml", "search.yaml", "facts.yaml", "tracker.csv", "progress.md")


@dataclass
class Part:
    key: str
    title: str
    ok: bool
    found: str
    fix: str = ""          # one thing to do, in plain words
    needed: bool = True    # False: Callback works without it, but less well
    fixer: str = ""        # what `callback repair` runs: installer | me | shim | browser


def info() -> dict:
    try:
        return json.loads((paths.ENGINE / "install.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def venv_python() -> Path:
    return paths.ENGINE / "venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def locked_versions() -> dict[str, str]:
    """{package: version} from scripts/requirements.lock."""
    try:
        text = (paths.ROOT / "scripts" / "requirements.lock").read_text(encoding="utf-8")
    except OSError:
        return {}
    return {m.group(1).lower(): m.group(2) for m in re.finditer(r"^([A-Za-z0-9_.-]+)==([^\s;\\]+)", text, re.M)}


PROBE = """import json, sys
from importlib import metadata
out = {"python": sys.version.split()[0], "have": {}, "broken": {}}
for dist, mod in (("python-jobspy", "jobspy"), ("pyyaml", "yaml"), ("playwright", "playwright.sync_api"), ("pypdf", "pypdf")):
    try:
        __import__(mod); out["have"][dist] = metadata.version(dist)
    except BaseException as e:
        out["broken"][dist] = f"{type(e).__name__}: {e}"[:200]
print(json.dumps(out))"""


def probe(python: Path | None = None) -> dict:
    """Ask the private Python to load every package. {} when it cannot even start."""
    py = python or venv_python()
    if not py.exists():
        return {}
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "PYTHONHOME")}
    try:
        r = subprocess.run([str(py), "-c", PROBE], capture_output=True, text=True, timeout=120, env=env, cwd=str(paths.ENGINE))
        return json.loads(r.stdout.strip().splitlines()[-1])
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        return {}


def check_python() -> Part:
    p = probe()
    fix = f"run: {paths.installer()}"
    if not p:
        return Part("python", "Private Python and job scraper", False, "not installed, or this folder was moved", fix, fixer="installer")
    if p["broken"]:
        return Part("python", "Private Python and job scraper", False, "missing: " + ", ".join(p["broken"]), fix, fixer="installer")
    want = locked_versions()
    old = [d for d, v in p["have"].items() if want.get(d) and want[d] != v]
    if old:
        return Part("python", "Private Python and job scraper", False, "out of date: " + ", ".join(old), fix, fixer="installer")
    return Part("python", "Private Python and job scraper", True, f"Python {p['python']}, scraper {p['have'].get('python-jobspy')}")


def _same_folder(text: str) -> bool:
    return str(paths.ROOT) in text or "%~dp0" in text


def check_command() -> Part:
    """`callback` starts this copy, from this folder."""
    title = 'The "callback" command'
    cb = "scripts\\cb" if os.name == "nt" else "scripts/cb"
    shim = info().get("shim") or ""
    if not shim:
        return Part("command", title, False, f"not added; {cb} works the same", f"run: {paths.installer()}", needed=False, fixer="installer")
    try:
        text = Path(shim).read_text(encoding="utf-8")
    except OSError:
        return Part("command", title, False, "it is gone", f"run: {paths.installer()}", fixer="installer")
    if MARK not in text or not _same_folder(text):
        return Part("command", title, False, "it points at another folder", f"run: {paths.installer()}", fixer="installer")
    try:
        r = subprocess.run([shim, "--version"], capture_output=True, text=True, timeout=60)
        works = r.returncode == 0 and "callback" in r.stdout
    except (OSError, subprocess.SubprocessError):
        works = False
    if not works:
        return Part("command", title, False, "it does not start", f"run: {paths.installer()}", fixer="installer")
    on_path = shutil.which("callback")
    if on_path and Path(on_path).resolve().parent == Path(shim).resolve().parent:
        return Part("command", title, True, "works")
    return Part("command", title, True, f"works in a new terminal window; here use {cb}")


def check_me() -> Part:
    title = "Your private folder (me)"
    me = paths.me_dir()
    fix = "run: callback init"
    missing = [f for f in ME_FILES if not (me / f).is_file()]
    if missing:
        return Part("me", title, False, "missing: " + ", ".join(missing), fix, fixer="me")
    t = me / ".write-test"
    try:
        t.write_text("ok", encoding="utf-8")
        t.unlink()
    except OSError as e:
        return Part("me", title, False, f"cannot be written ({e.strerror})", f"make sure {me} belongs to you, or move the Callback folder into your home folder")
    return Part("me", title, True, "ready")


# ---------------------------------------------------------------- the browser

def prove_browser(force: bool = False) -> dict:
    """Print one small page to PDF with the browser. Remembered until the browser changes."""
    from .build import _chrome_pdf, find_chrome
    exe = find_chrome()
    if not exe:
        return {"ok": False, "exe": "", "error": "no Chrome, Edge or Chromium found"}
    memo = paths.ENGINE / "browser.json"
    stamp = Path(exe).stat().st_mtime
    try:
        old = json.loads(memo.read_text(encoding="utf-8"))
        fresh = old.get("ok") or datetime.now() - datetime.fromisoformat(old["at"]) < timedelta(days=1)
        if not force and old.get("exe") == exe and old.get("mtime") == stamp and fresh:
            return old  # a failure is tried again after a day, or by callback repair
    except (OSError, ValueError, KeyError):
        pass
    err = ""
    with tempfile.TemporaryDirectory() as tmp:
        page, pdf = Path(tmp) / "t.html", Path(tmp) / "t.pdf"
        page.write_text("<!doctype html><title>Callback</title><p>Callback browser test.</p>", encoding="utf-8")
        try:
            err = _chrome_pdf(exe, page, pdf) or ""
        except Exception as e:  # noqa: BLE001
            err = f"{type(e).__name__}: {e}"
        ok = pdf.is_file() and pdf.read_bytes()[:4] == b"%PDF"
    got = {"ok": ok, "exe": exe, "mtime": stamp, "at": datetime.now().isoformat(timespec="seconds"), "error": "" if ok else str(err)[-300:]}
    try:
        memo.parent.mkdir(parents=True, exist_ok=True)
        memo.write_text(json.dumps(got), encoding="utf-8")
    except OSError:
        pass
    return got


def check_browser(force: bool = False) -> Part:
    b = prove_browser(force)
    title = "Browser (for PDFs and filling forms)"
    if b["ok"]:
        return Part("browser", title, True, _browser_name(b["exe"]), needed=False)
    if b["exe"] and sys.platform.startswith("linux") and "shared libraries" in b["error"]:
        return Part("browser", title, False, "it is here, but Linux is missing parts it needs",
                    "install Google Chrome from your software centre, or ask whoever runs this computer to run: "
                    f"sudo {venv_python()} -m playwright install-deps chromium", needed=False)
    if not b["exe"] and sys.platform.startswith("linux"):
        r = subprocess.run([str(venv_python()), "-m", "playwright", "--version"], capture_output=True, text=True) if venv_python().exists() else None
        if r and "shared libraries" in (r.stderr or "") + (r.stdout or ""):
            return Part("browser", title, False, "Linux is missing parts that a browser needs",
                        "install Google Chrome from your software centre. Or ask whoever runs this computer to run: "
                        f"sudo apt-get install -y libatomic1 && sudo {venv_python()} -m playwright install-deps chromium   and then run: callback repair",
                        needed=False)
    return Part("browser", title, False, "none found" if not b["exe"] else "it does not start",
                "run: callback repair, or install Google Chrome", needed=False, fixer="browser")


def _browser_name(exe: str) -> str:
    low = exe.lower()
    if str(paths.ENGINE).lower() in low:
        return "Callback's own Chromium"
    return ("Microsoft Edge" if "edge" in low else "Brave" if "brave" in low else "Chromium" if "chromium" in low else "Google Chrome")


def parts(force_browser: bool = False) -> list[Part]:
    return [check_python(), check_command(), check_me(), check_browser(force_browser)]


# ---------------------------------------------------------------- called by the installers

def record(mode: str, shim: str, profile: str) -> None:
    subprocess.run([sys.executable, str(paths.ROOT / "scripts" / "init_me.py")], cwd=paths.ROOT, check=True)
    old = info()
    profiles = [p for p in dict.fromkeys((old.get("profiles") or []) + [profile]) if p]
    data = {"root": str(paths.ROOT), "mode": mode, "shim": shim, "profiles": profiles, "version": __version__,
            "first_installed": old.get("first_installed") or datetime.now().isoformat(timespec="seconds"),
            "installed": datetime.now().isoformat(timespec="seconds"), "system": sys.platform}
    paths.ENGINE.mkdir(exist_ok=True)
    (paths.ENGINE / "install.json").write_text(json.dumps(data, indent=1), encoding="utf-8")


def report(ps: list[Part]) -> str:
    out = []
    for p in ps:
        word = "ok     " if p.ok else ("PROBLEM" if p.needed else "note   ")
        out.append(f"{word}  {p.title}: {p.found}")
        if not p.ok and p.fix:
            out.append(f"         {'To fix it, ' if p.needed else 'What you can do: '}{p.fix}")
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="callback.install")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("browser")
    r = sub.add_parser("record")
    for f in ("--mode", "--shim", "--profile"):
        r.add_argument(f, default="")
    v = sub.add_parser("verify")
    v.add_argument("--quiet", action="store_true")
    a = ap.parse_args(argv)
    if a.cmd == "browser":
        from .build import find_chrome
        print(find_chrome() or "")
        return 0
    if a.cmd == "record":
        record(a.mode, a.shim, a.profile)
        return 0
    ps = parts(force_browser=True)
    if not a.quiet:
        print("Checks:")
        print(report(ps))
    return 0 if all(p.ok or not p.needed for p in ps) else 1


if __name__ == "__main__":
    raise SystemExit(main())
