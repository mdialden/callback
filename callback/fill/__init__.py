"""Prepare and fill applications (playbook 08).

Online forms (level L4): open each ready application in its own tab in a dedicated browser profile, fill
what the answer bank covers, attach the resume and cover letter, step through multi-page forms, and stop.
The person presses Submit. Every other route (email, phone, walk-in, paper, agency) gets a kit from
routes.py, and every role gets a copy-paste apply sheet.

    from callback.fill import run_fill, refill, table
    results = run_fill(answers, items)
    print(table(results))

Chrome is started with its own profile in me/browser-profile (never the person's everyday profile)
unless CALLBACK_CDP_PORT points at a browser they opened themselves.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from .. import paths
from ..build import find_chrome
from . import forms  # noqa: F401
from .cdp import Browser, CDPError  # noqa: F401
from .progress import Progress

ORDER = {"Just Submit": 0, "Needs you": 1, "Blocked": 2, "Waiting": 3}


def profile_port(profile_dir: Path | None = None) -> int | None:
    """The debugging port of the browser running on Callback's own profile, or None. Chrome writes the port and a private address
    into its profile folder; both must match, so another program's browser on the same port is never mistaken for ours."""
    prof = Path(profile_dir or paths.me("browser-profile"))
    try:
        port, address = (prof / "DevToolsActivePort").read_text(encoding="utf-8").split()[:2]
        with urllib.request.urlopen(f"http://127.0.0.1:{int(port)}/json/version", timeout=15) as r:
            return int(port) if json.load(r).get("webSocketDebuggerUrl", "").endswith(address) else None
    except (OSError, ValueError):
        return None


# A small helper that holds a headless browser: it closes the browser when its input ends, which happens however the program that
# started it stops, also when that one is killed. It is the browser's parent, so it can never stop another program by mistake.
KEEPER = """
import os, signal, subprocess, sys, threading
p = subprocess.Popen(sys.argv[1:], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
def end():
    sys.stdin.buffer.read()
    p.terminate()
    try:
        p.wait(8)
    except subprocess.TimeoutExpired:
        p.kill()
threading.Thread(target=end, daemon=True).start()
code = p.wait()
if os.name != "nt":
    try:
        os.killpg(p.pid, signal.SIGKILL)  # a part of the browser can stay behind, busy, after the browser itself has ended
    except OSError:
        pass
sys.exit(code)
"""


class Tied(subprocess.Popen):
    """A headless browser that ends with this program. Nobody can see its forms, so there is nothing to keep open."""

    def __init__(self, args):
        own = {"creationflags": 0x00000208} if os.name == "nt" else {"start_new_session": True}  # Ctrl+C reaches us, not the helper
        super().__init__([sys.executable, "-I", "-c", KEEPER, *args], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **own)

    def terminate(self) -> None:
        try:
            self.stdin.close()
        except OSError:
            pass
        try:
            self.wait(30)
        except subprocess.TimeoutExpired:
            pass

    kill = terminate


def _start(prof: Path, port: int, headless: bool, url: str = "") -> subprocess.Popen:
    chrome = find_chrome()
    if not chrome:
        raise RuntimeError("No Chrome, Chromium or Edge found. Install one, or use the apply sheets instead (no browser needed).")
    prof.mkdir(parents=True, exist_ok=True)
    (prof / "DevToolsActivePort").unlink(missing_ok=True)
    args = [chrome, f"--remote-debugging-port={port}", f"--user-data-dir={prof}", "--no-first-run",
            "--no-default-browser-check", "--remote-allow-origins=http://127.0.0.1", "--disable-backgrounding-occluded-windows"]
    if headless:
        args.append("--headless=new")
    if sys.platform.startswith("linux") and hasattr(os, "geteuid") and os.geteuid() == 0:
        args.append("--no-sandbox")
    args.append(url or "about:blank")
    if headless:
        return Tied(args)
    # On its own, so that stopping Callback (or closing the terminal) leaves the person's filled forms open.
    own = {"creationflags": 0x00000208} if os.name == "nt" else {"start_new_session": True}
    return subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **own)


def open_browser(port: int | None = None, headless: bool = False, profile_dir: Path | None = None, wait: float = 150) -> tuple[int, subprocess.Popen | None]:
    """(port, process or None) of a running browser. With a port, or CALLBACK_CDP_PORT: the browser the person opened there.
    Otherwise Callback's own profile: the one already running, or a new one on a port that Chrome picks."""
    given = port or int(os.environ.get("CALLBACK_CDP_PORT") or 0)
    if given:
        return given, launch(given, profile_dir, headless)
    prof = Path(profile_dir or paths.me("browser-profile"))
    now = profile_port(prof)
    if now:
        return now, None
    proc = _start(prof, 0, headless)
    end = time.monotonic() + wait
    while time.monotonic() < end:
        now = profile_port(prof)
        if now:
            return now, proc
        if proc.poll() is not None and proc.returncode:
            break
        time.sleep(0.25)
    if proc.poll() is None:
        proc.terminate()  # it never opened its port, so no form is in it
    raise RuntimeError("the browser did not start. Is another window open on Callback's browser profile? Close it and try again")


def launch(port: int, profile_dir: Path | None = None, headless: bool = False) -> subprocess.Popen | None:
    """Start Chrome with the dedicated profile on this port, or reuse the one already listening there (None)."""
    try:
        Browser(port).close()
        return None
    except Exception:  # noqa: BLE001
        pass
    proc = _start(Path(profile_dir or paths.me("browser-profile")), port, headless)
    end = time.monotonic() + 150  # a busy or old computer needs more than a few seconds
    while time.monotonic() < end and not (proc.poll() is not None and proc.returncode):
        try:
            Browser(port).close()
            return proc
        except Exception:  # noqa: BLE001
            time.sleep(0.25)
    if proc.poll() is None:
        proc.terminate()
    raise RuntimeError("the browser did not open its debugging port")


def log(path: Path, **rec) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    rec["at"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec) + "\n")


def fill_one(browser, item: dict, answers: dict, log_path: Path | None = None, progress=None, max_steps: int = 6, store=None,
             reuse_tab=None) -> dict:
    from .engine import fill_one as _f
    return _f(browser, item, answers, log_path, progress, max_steps, store, reuse_tab)


def run_fill(answers: dict, items: list[dict], port: int | None = None, headless: bool = False,
             log_path: Path | None = None, progress: Progress | None = None, pause: float = 1.0, store=None,
             max_tabs: int | None = None, retries: int = 2, browser=None) -> list[dict]:
    """Fill each item in its own tab, one at a time, with a pause between roles. Stops if the kill switch exists.
    At most `max_tabs` tabs stay open for the person; roles past the cap come back as verdict 'Waiting'.
    A crashed or closed tab is retried up to `retries` times (recover.py)."""
    from . import recover
    if browser is None:
        port, _ = open_browser(port, headless)
    b = browser or Browser(port)
    progress = progress or Progress()
    cap = recover.max_tabs(max_tabs)
    out = []
    try:
        for i, it in enumerate(items):
            if paths.is_killed():
                break
            try:
                open_ids = {t["id"] for t in b.targets()}
            except Exception:  # noqa: BLE001
                open_ids = set()
            waiting = recover.open_tabs(open_ids, progress)
            if len(waiting) >= cap:
                out += [{"id": x.get("id"), "company": x.get("company"), "title": x.get("title"), "verdict": "Waiting",
                         "reasons": [f"{len(waiting)} tabs are open for you (cap {cap}): submit or close some, then run fill again"],
                         "notes": []} for x in items[i:]]
                break
            if i:
                time.sleep(pause)
            out.append(recover.fill_with_recovery(b, it, answers, fill_one, progress, retries, log_path=log_path, store=store))
        return out
    finally:
        if browser is None:
            b.close()


def refill(answers: dict, items_by_id: dict[str, dict], port: int | None = None, headless: bool = False,
           progress: Progress | None = None, ids: list[str] | None = None, store=None) -> list[dict]:
    """Reopen and refill roles whose tab was closed or lost (from the progress log), or the ids given."""
    port, _ = open_browser(port, headless)
    b = Browser(port)
    progress = progress or Progress()
    try:
        open_ids = {t["id"] for t in b.targets()}
        todo = [progress.latest()[str(i)] for i in ids if str(i) in progress.latest()] if ids else progress.lost(open_ids)
        out = []
        for e in todo:
            if paths.is_killed():
                break
            item = {**{k: e.get(k) for k in ("id", "company", "title", "url", "ats")}, **(items_by_id.get(str(e.get("id"))) or {})}
            from . import recover
            out.append(recover.fill_with_recovery(b, item, answers, fill_one, progress, store=store))
        return out
    finally:
        b.close()


def table(results: list[dict], guidance: str = "some_help") -> str:
    rows = sorted(results, key=lambda r: ORDER.get(r.get("verdict"), 3))
    counts = {k: sum(r.get("verdict") == k for r in results) for k in ORDER}
    lines = [f"Just Submit: {counts['Just Submit']}  Needs you: {counts['Needs you']}  Blocked: {counts['Blocked']}"
             + (f"  Waiting: {counts['Waiting']}" if counts['Waiting'] else ""), "",
             "| # | Employer | Role | Status | What is left for you | At Submit |", "|---|---|---|---|---|---|"]
    for i, r in enumerate(rows, 1):
        left = "; ".join(r.get("reasons") or []) or "check every field, then press Submit"
        notes = "; ".join(r.get("notes") or []) or "-"
        lines.append(f"| {i} | {r.get('company') or ''} | {r.get('title') or ''} | {r.get('verdict')} | "
                     f"{left.replace('|', '/')} | {notes.replace('|', '/')} |")
    if guidance == "step_by_step":
        lines += ["", "How to finish each tab:", "1. Click the tab whose title starts with [Just Submit].",
                  "2. Scroll through and read every answer; fix anything that looks wrong.",
                  "3. Press the button outlined in orange (Submit). If a 'not a robot' check appears, do it yourself.",
                  "4. Tell me 'submitted <number>' so I can track it.",
                  "For [Needs you] tabs, answer the items listed, then press Submit. [Blocked] tabs say why and what to do next."]
    return "\n".join(lines)
