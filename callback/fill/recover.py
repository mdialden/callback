"""Crash recovery for tab filling.

On busy days a large share of fill attempts end with "Page crashed" or "Target page, context or browser has
been closed" (seen most on Greenhouse and Ashby forms, often when many heavy tabs are open at once). So:

- a cap on how many tabs are left open for the person at once (default 6, CALLBACK_MAX_TABS or --max-tabs);
  roles past the cap wait for the next `fill` run instead of opening more tabs;
- a crashed or closed page is detected from the error text and from Chrome's Inspector.targetCrashed event;
- the role is retried a bounded number of times (default 2): if the page is still there it is re-read and only
  the empty fields are filled; if it is gone, the posting is reopened in a new tab and filled again;
- every attempt is written to the progress log with a plain status ("Recovering: page crashed, attempt 2 of 3").
"""
from __future__ import annotations

import os
import re
import time

CRASH_RE = re.compile(r"page crashed|target crashed|target (page, context or browser has been )?closed|"
                      r"has been closed|session with given id not found|no target with given id|"
                      r"inspected target navigated or closed|websocket closed|node bridge closed|"
                      r"cannot find context with specified id|execution context was destroyed", re.I)
DONE = ("Submitted", "Skipped")


def is_crash(err) -> bool:
    return bool(CRASH_RE.search(str(err or "")))


def crashed(tab) -> bool:
    """True when Chrome reported that this tab's renderer crashed."""
    b = getattr(tab, "b", None)
    for ev in list(getattr(b, "events", []) or []):
        if ev.get("method") in ("Inspector.targetCrashed", "Target.targetCrashed"):
            if ev.get("sessionId") in (None, getattr(tab, "session", None)) or \
                    (ev.get("params") or {}).get("targetId") == getattr(tab, "target_id", None):
                return True
    return False


def max_tabs(given: int | None = None) -> int:
    try:
        return max(1, int(given or os.environ.get("CALLBACK_MAX_TABS") or 6))
    except ValueError:
        return 6


def open_tabs(open_ids: set[str], progress) -> list[dict]:
    """Our roles whose tab is still open and still waiting for the person."""
    if progress is None:
        return []
    return [e for e in progress.latest().values() if e.get("tab") in open_ids and e.get("verdict") not in DONE]


def status_line(attempt: int, total: int, why: str) -> str:
    kind = "page crashed" if re.search(r"crash", why, re.I) else "tab or browser closed" if re.search(r"closed|not found", why, re.I) else "tab lost"
    return f"Recovering: {kind}, attempt {attempt} of {total}"


def fill_with_recovery(browser, item: dict, answers: dict, fill_one, progress=None, retries: int = 2,
                       sleep=time.sleep, log_path=None, store=None, max_steps: int = 6) -> dict:
    """fill_one(browser, item, answers, log_path, progress, max_steps, store, reuse_tab=None) with bounded retries.
    A result with `crashed` set is retried: on the same page when it is still open, else in a new tab."""
    total = retries + 1
    res: dict = {}
    reuse = None
    for attempt in range(1, total + 1):
        res = fill_one(browser, item, answers, log_path, None, max_steps, store, reuse_tab=reuse)
        if not res.get("crashed"):
            res["attempts"] = attempt
            if attempt > 1:
                res.setdefault("notes", []).append(f"recovered after {attempt - 1} crash(es)")
            if progress is not None:
                progress.record(res)
            return res
        why = (res.get("reasons") or ["tab lost"])[0]
        if attempt == total:
            break
        if progress is not None:
            progress.record({**res, "verdict": "Recovering", "reasons": [status_line(attempt + 1, total, why), why]})
        reuse = None
        tid = res.get("tab")
        try:
            alive = {t["id"] for t in browser.targets()}
        except Exception:  # noqa: BLE001
            alive = set()
        if tid and tid in alive and not re.search(r"crash", why, re.I):
            try:
                reuse = browser.attach(tid)  # the page is still there: re-read it, fill only the empty fields
            except Exception:  # noqa: BLE001
                reuse = None
        elif tid and tid in alive:
            try:
                browser.call("Target.closeTarget", {"targetId": tid})  # a crashed renderer cannot be reused
            except Exception:  # noqa: BLE001
                pass
        sleep(min(2.0 * attempt, 6.0))
    res = {**res, "verdict": "Needs you", "attempts": total,
           "reasons": [f"the tab crashed {total} times ({(res.get('reasons') or ['?'])[0][:80]}): open the link yourself, "
                       f"or run `fill refill {item.get('id')}` later"]}
    res.pop("crashed", None)
    if progress is not None:
        progress.record(res)
    return res
