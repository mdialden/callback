"""`callback repair`: test every part for real, fix what can be fixed, and say the rest in plain words.

    callback repair              # test, fix, test again
    callback repair --check      # only test
    callback repair --offline    # leave out the tests that need the internet
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from . import install, paths, schedule
from .install import Part


def check_files() -> list[Part]:
    """Every settings file can be read, and saved results are not damaged."""
    from . import yamlite
    out = []
    for name in ("answers.yaml", "policy.yaml", "search.yaml", "facts.yaml"):
        f = paths.me(name)
        if not f.is_file():
            continue
        try:
            yamlite.load_file(f)
        except Exception as e:  # noqa: BLE001
            from .ui import friendly_error
            lines = friendly_error(e, "repair", paths.me_dir())
            out.append(Part("files", f"Your file {name}", False, lines[0], lines[-1].removeprefix("Fix: ")))
    base = paths.me("runs")
    for f in sorted(base.glob("*/*.json")) if base.is_dir() else []:
        try:
            json.loads(f.read_text(encoding="utf-8"))
        except ValueError:
            out.append(Part("results", f"Saved results {f.parent.name}/{f.name}", False, "damaged", "run: callback daily", fixer=f"damaged:{f}"))
        except OSError:
            pass
    return out or [Part("files", "Your saved files", True, "all can be read")]


def check_internet() -> Part:
    ok = schedule.online(tries=1)
    return Part("internet", "Internet", ok, "works" if ok else "no job site can be reached",
                "" if ok else "check your connection, then run callback repair again. Work and school networks may block job sites")


def check_scraper(prof) -> Part:
    """One small real search with the main scraper."""
    title = "Main job scraper (Indeed and others)"
    try:
        from .sources import jobspy_boards
        if not jobspy_boards.available():
            return Part("scraper", title, False, "not installed", f"run: {paths.installer()}", fixer="installer")
        a = prof.answers if prof else {}
        work = str((a.get("goal") or {}).get("target_work") or "assistant").split(";")[0].split(",")[0]
        pl = a.get("places") or {}
        place = str((pl.get("regions_cities") or [""])[0] or "")
        cc = str((pl.get("countries") or ["US"])[0])
        rows = jobspy_boards.search("indeed", work, place, cc, results=5)
    except Exception as e:  # noqa: BLE001
        return Part("scraper", title, False, f"Indeed did not answer ({type(e).__name__})",
                    "nothing to do now: other job sites still work, and Callback tries Indeed again tomorrow", needed=False)
    if not rows:
        return Part("scraper", title, True, "it ran, but Indeed has nothing for your exact words today")
    return Part("scraper", title, True, f"works, {len(rows)} live openings read just now")


def check_blocked() -> Part | None:
    try:
        hosts = json.loads((paths.me(".cache") / "blocked-hosts.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not hosts:
        return None
    return Part("blocked", "Job sites that said no", False, ", ".join(sorted(hosts)[:6]),
                "nothing to do: Callback never forces a site. It asks again after three days", needed=False)


def check_timer() -> Part | None:
    """Only when there is one, or there should be one."""
    h = schedule.health()
    if h["state"] == "none":
        asked = (paths.me("receipts") / "timer.json").is_file()
        # never put back by itself: taking a timer out is the person's choice
        return Part("timer", "Daily timer", False, "it was on before, and is gone now", "to have it again: callback schedule install --yes",
                    needed=False) if asked else None
    if h["state"] in ("ok", "waiting", "running"):
        return Part("timer", "Daily timer", True, h["detail"])
    if h["state"] == "off":
        return Part("timer", "Daily timer", False, "you switched it off", "to turn it on again: callback schedule start", needed=False)
    if h["state"] == "other":
        return Part("timer", "Daily timer", False, h["detail"], "to use this folder instead: callback schedule install --yes", needed=False)
    where = schedule.protected_folder()
    if where and h["state"] in ("failed", "silent"):
        return Part("timer", "Daily timer", False, f"a Mac does not let it open {where}, where the Callback folder is",
                    f"move the Callback folder into your home folder, then run there: {paths.installer()}")
    return Part("timer", "Daily timer", False, h["detail"], "run: callback schedule install --yes", fixer="timer")


def every_check(offline: bool = False, force_browser: bool = False) -> list[Part]:
    ps = install.parts(force_browser)
    ps += check_files()
    prof = None
    try:
        from .profile import load
        prof = load()
    except Exception:  # noqa: BLE001  (named by check_files)
        pass
    if not offline:
        net = check_internet()
        ps.append(net)
        if net.ok:
            ps.append(check_scraper(prof))
    ps += [p for p in (check_blocked(), check_timer()) if p]
    return ps


# ---------------------------------------------------------------- fixing

def _installer_command() -> list[str]:
    if os.name == "nt":
        return ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(paths.ROOT / "install.ps1"), "-NoGuide"]
    return ["sh", str(paths.ROOT / "install.sh"), "--no-guide"]


def fix(part: Part, out=print) -> bool:
    """Try the one fix for this part. True when something was done."""
    f = part.fixer
    if f == "installer":
        if os.name == "nt" and sys.prefix != sys.base_prefix and str(paths.ENGINE).lower() in sys.prefix.lower():
            out("Windows cannot replace a program while it runs. Close this and run: " + paths.installer())
            return False
        out("Running the installer again. It keeps what works.")
        return subprocess.run(_installer_command(), cwd=paths.ROOT).returncode == 0
    if f == "me":
        return subprocess.run([sys.executable, str(paths.ROOT / "scripts" / "init_me.py")], cwd=paths.ROOT).returncode == 0
    if f == "browser":
        out("Adding a private copy of Chromium. This can take a minute.")
        return subprocess.run([sys.executable, "-m", "playwright", "install", "--no-shell", "chromium"], capture_output=True).returncode == 0
    if f == "timer":
        at = schedule.health()["at"] or (7, 0)
        schedule.want_proof()
        out(schedule.install(at[0], at[1]))
        schedule.ask_for_proof()
        return True
    if f.startswith("damaged:"):
        p = Path(f.partition(":")[2])
        p.replace(p.with_name(p.name + ".damaged"))
        out(f"Set aside the damaged file {p.parent.name}/{p.name}.")
        return True
    return False


def command(a, out=print) -> int:
    ps = every_check(a.offline, force_browser=not a.check)
    bad = [p for p in ps if not p.ok]
    if not a.json:
        out(install.report(ps))
    done, tried = [], set()
    if not a.check:
        for p in bad:
            if p.fixer and p.fixer not in tried:
                tried.add(p.fixer)
                if not a.json:
                    out(f"\nFixing: {p.title}")
                if fix(p, (lambda *_: None) if a.json else out):
                    done.append(p.title)
        if done:
            ps = every_check(a.offline)
            bad = [p for p in ps if not p.ok]
            if not a.json:
                out("\nAfter fixing:")
                out(install.report(ps))
    need = [p for p in bad if p.needed]
    if a.json:
        out(json.dumps({"ok": not need, "fixed": done, "checks": [{"key": p.key, "title": p.title, "ok": p.ok, "found": p.found, "fix": p.fix,
                                                                   "needed": p.needed} for p in ps]}, indent=1, ensure_ascii=False))
        return 1 if need else 0
    if need:
        out(f"\n{len(need)} thing{'s' if len(need) != 1 else ''} still need{'s' if len(need) == 1 else ''} you: see \"To fix it\" above.")
        return 1
    out("\nEverything Callback needs is working." + (" The notes above can stay as they are." if bad else ""))
    out("Next: callback next")
    return 0


def add_arguments(p) -> None:
    p.add_argument("--check", action="store_true", help="only test; change nothing")
    p.add_argument("--offline", action="store_true", help="leave out the tests that need the internet")
    p.add_argument("--json", action="store_true")
