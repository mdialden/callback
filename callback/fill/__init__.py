"""Tab filling (playbook 08, level L4): open each ready application in a separate browser profile,
fill what the answer bank covers, attach the resume and cover letter, and stop. The person presses Submit.

    from callback.fill import run_fill
    table = run_fill(prof, items, port=9333)

Chrome is started with its own profile in me/browser-profile (never the person's everyday profile)
unless they point CALLBACK_CDP_PORT at a browser they opened themselves.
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
from . import forms
from .cdp import Browser, CDPError


def launch(port: int = 9333, profile_dir: Path | None = None, headless: bool = False) -> subprocess.Popen | None:
    """Start Chrome with the dedicated profile, or reuse one already listening on the port."""
    try:
        Browser(port).close()
        return None
    except Exception:  # noqa: BLE001
        pass
    chrome = find_chrome()
    if not chrome:
        raise RuntimeError("No Chrome, Chromium or Edge found. Install one, or use /fill apply sheets instead (no browser needed).")
    prof = profile_dir or paths.me("browser-profile")
    prof.mkdir(parents=True, exist_ok=True)
    args = [chrome, f"--remote-debugging-port={port}", f"--user-data-dir={prof}", "--no-first-run",
            "--no-default-browser-check", "--remote-allow-origins=*"]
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


def fill_one(browser: Browser, item: dict, answers: dict, log_path: Path) -> dict:
    url = item.get("apply_url") or item.get("url")
    direct = forms.greenhouse_direct(url)
    if direct:
        url = direct
    tab = browser.new_tab("about:blank")
    try:
        tab.goto(url)
        tab.eval(forms.GUARD_JS)
        page = json.loads(tab.eval(forms.INSPECT_JS))
        blocker = forms.detect_blockers(page) if not page.get("fields") or forms.CAPTCHA_RE.search(" ".join(page.get("frames") or [])) else None
        ctx = {"country": item.get("country"), "company": item.get("company"), "source_label": item.get("source_label"),
               "pay_range": item.get("pay_range")}
        files = {k: v for k, v in (item.get("files") or {}).items() if v and Path(v).is_file()}
        plan = forms.plan_fill(page.get("fields") or [], answers, ctx, files) if not blocker else []
        filled = 0
        for p in plan:
            if p["action"] == "fill":
                r = tab.eval(forms.fill_js(p["uid"], p["kind"], p["value"]))
                p["result"] = r
                filled += r == "ok"
            elif p["action"] == "file":
                p["result"] = "ok" if tab.set_files(f'[data-cb="{p["uid"]}"]', [str(Path(p["value"]).resolve())]) else "missing"
                filled += p["result"] == "ok"
        verdict, reasons = forms.outcome(plan, blocker)
        if not page.get("fields") and not blocker:
            verdict, reasons = "Needs you", ["no form fields found: the apply button may open a separate site or need an account"]
        tab.set_title_prefix(f"[{verdict}]")
        log(log_path, id=item.get("id"), company=item.get("company"), title=item.get("title"), url=url, verdict=verdict,
            reasons=reasons, filled=filled, fields=len(plan), ats=item.get("ats"))
        return {"id": item.get("id"), "company": item.get("company"), "title": item.get("title"), "verdict": verdict,
                "reasons": reasons, "filled": filled, "fields": len(plan), "tab": tab.target_id,
                "quirk": forms.QUIRKS.get((item.get("ats") or "").lower(), "")}
    except (CDPError, OSError, ValueError) as e:
        log(log_path, id=item.get("id"), url=url, verdict="Blocked", reasons=[str(e)])
        return {"id": item.get("id"), "company": item.get("company"), "title": item.get("title"), "verdict": "Blocked",
                "reasons": [f"could not open or read the form: {e}"], "filled": 0, "fields": 0, "tab": None, "quirk": ""}


def run_fill(answers: dict, items: list[dict], port: int | None = None, headless: bool = False,
             log_path: Path | None = None) -> list[dict]:
    port = port or int(os.environ.get("CALLBACK_CDP_PORT", "9333"))
    launch(port, headless=headless)
    b = Browser(port)
    log_path = log_path or paths.me("runs", datetime.now().strftime("%Y-%m-%d"), "fill-log.jsonl")
    try:
        return [fill_one(b, it, answers, log_path) for it in items]
    finally:
        b.close()


def table(results: list[dict]) -> str:
    order = {"Just Submit": 0, "Needs you": 1, "Blocked": 2}
    lines = ["| # | Employer | Role | Status | What is left for you |", "|---|---|---|---|---|"]
    for i, r in enumerate(sorted(results, key=lambda r: order.get(r["verdict"], 3)), 1):
        left = "; ".join(r["reasons"]) or "check every field, then press Submit"
        lines.append(f"| {i} | {r['company']} | {r['title']} | {r['verdict']} | {left} |")
    return "\n".join(lines)
