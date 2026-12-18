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
import time
from datetime import datetime, timezone
from pathlib import Path

from .. import paths
from ..build import find_chrome
from . import forms  # noqa: F401
from .cdp import Browser, CDPError  # noqa: F401
from .progress import Progress

ORDER = {"Just Submit": 0, "Needs you": 1, "Blocked": 2, "Waiting": 3}


def launch(port: int = 9333, profile_dir: Path | None = None, headless: bool = False) -> subprocess.Popen | None:
    """Start Chrome with the dedicated profile, or reuse one already listening on the port."""
    try:
        Browser(port).close()
        return None
    except Exception:  # noqa: BLE001
        pass
    chrome = find_chrome()
    if not chrome:
        raise RuntimeError("No Chrome, Chromium or Edge found. Install one, or use the apply sheets instead (no browser needed).")
    prof = profile_dir or paths.me("browser-profile")
    prof.mkdir(parents=True, exist_ok=True)
    args = [chrome, f"--remote-debugging-port={port}", f"--user-data-dir={prof}", "--no-first-run",
            "--no-default-browser-check", "--remote-allow-origins=http://127.0.0.1"]
    if headless:
        args.append("--headless=new")
    proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(60):
        try:
            Browser(port).close()
            return proc
        except Exception:  # noqa: BLE001
            time.sleep(0.25)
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


def _port(port: int | None) -> int:
    return port or int(os.environ.get("CALLBACK_CDP_PORT", "9333"))


def run_fill(answers: dict, items: list[dict], port: int | None = None, headless: bool = False,
             log_path: Path | None = None, progress: Progress | None = None, pause: float = 1.0, store=None,
             max_tabs: int | None = None, retries: int = 2, browser=None) -> list[dict]:
    """Fill each item in its own tab, one at a time, with a pause between roles. Stops if the kill switch exists.
    At most `max_tabs` tabs stay open for the person; roles past the cap come back as verdict 'Waiting'.
    A crashed or closed tab is retried up to `retries` times (recover.py)."""
    from . import recover
    if browser is None:
        port = _port(port)
        launch(port, headless=headless)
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
    port = _port(port)
    launch(port, headless=headless)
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
