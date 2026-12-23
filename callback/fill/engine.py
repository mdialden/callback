"""The tab filler. One tab per role in the dedicated browser profile: open, guard, read, fill from the answer
bank, attach files, step through multi-page forms (stops at Review), and stop at anything that is the
person's: bot checks, consent and legal pages, sign-in, final Submit.

fill_tab() works on any object with the Tab interface, so it is tested with a fake tab and no browser.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

from .. import answers as bank
from . import accounts, forms, guard, quirks, recover, routes
from .cdp import FIND_JS as cdp_FIND_JS, CDPError
from .guard import SubmitRefused

FOCUS_JS = cdp_FIND_JS + r"""
((uid) => { const f = __cbFind(`[data-cb="${uid}"]`); if (!f) return 'missing'; const el = f.els[0];
  if (el.ownerDocument.activeElement !== el) el.focus(); return el.ownerDocument.activeElement === el ? 'ok' : 'not-focused'; })
"""
TYPED_KINDS = {"text", "email", "tel", "url", "textarea", "search", "number"}
TEXT_KINDS = {"text", "email", "tel", "number", "url", "textarea", "select", "search", "date", "month"}


def read(tab) -> dict:
    page = json.loads(tab.eval(forms.INSPECT_JS) or "{}")
    page.setdefault("fields", [])
    return page


def _sig(page: dict) -> tuple:
    return tuple((f.get("label"), f.get("kind")) for f in page.get("fields") or [])


def fill_combo(tab, p: dict, sleep=time.sleep) -> str:
    sel = f'[data-cb="{p["uid"]}"]'
    r = tab.click(sel)
    if r != "ok":
        return r
    sleep(0.5)
    want = str(p["value"])
    opts = tab.eval(forms.OPTIONS_JS) or []
    if not opts and tab.click(sel) == "ok":  # it was open already and the click closed it
        sleep(0.5)
        opts = tab.eval(forms.OPTIONS_JS) or []
    if p.get("searchable") and bank.pick_option([o["text"] for o in opts], p["value"]) is None:
        # Type only into the dropdown itself: if focus is elsewhere, typing would land in another field.
        focused = tab.eval("{" + FOCUS_JS + f"({json.dumps(p['uid'])})" + "}")
        if focused == "ok":
            tab.type_text(want[:40])
            sleep(1.0)
    opts = tab.eval(forms.OPTIONS_JS) or []
    pick = bank.pick_option([o["text"] for o in opts], p["value"])
    if pick is None:
        try:
            tab.press("Escape")
        except (SubmitRefused, CDPError):
            pass
        return "no-option"
    o = next(o for o in opts if o["text"] == pick)
    forms.press_option(tab, o)
    sleep(0.4)
    return "ok"


def fill_pill(tab, p: dict) -> str:
    opts = p.get("options") or []
    pick = bank.pick_option(opts, p["value"])
    if pick is None:
        return "no-option"
    return tab.click(f'[data-cb="{p["uid"]}"] [data-cb-opt="{opts.index(pick)}"]')


def apply_plan(tab, plan: list[dict], sleep=time.sleep) -> int:
    filled = 0
    for p in plan:
        try:
            if p["action"] == "file":
                p["result"] = "ok" if tab.set_files(f'[data-cb="{p["uid"]}"]', [str(Path(p["value"]).resolve())]) else "missing"
                sleep(1.5)  # parsers run after an upload
            elif p["action"] == "fill":
                kind = p.get("kind")
                if kind == "combobox":
                    p["result"] = fill_combo(tab, p, sleep)
                elif kind == "pills":
                    p["result"] = fill_pill(tab, p)
                elif kind in TYPED_KINDS and hasattr(tab, "type_into"):
                    p["result"] = tab.type_into(f'[data-cb="{p["uid"]}"]', str(p["value"]))
                    if p["result"] != "ok":  # a masked or formatted box: set the value directly instead
                        p["result"] = tab.eval(forms.fill_js(p["uid"], kind, p["value"]))
                else:
                    p["result"] = tab.eval(forms.fill_js(p["uid"], kind, p["value"]))
            else:
                continue
        except SubmitRefused as e:
            p["result"] = f"refused: {e}"
        except CDPError as e:
            p["result"] = f"error: {str(e)[:80]}"
        filled += p.get("result") == "ok"
        sleep(0.15)
    return filled


def read_back(tab, plan: list[dict]) -> int:
    """Re-read every text answer; one the page dropped or a parser cleared is marked 'not kept'."""
    lost = 0
    for p in plan:
        if p["action"] == "fill" and p.get("result") == "ok" and p.get("kind") in TEXT_KINDS:
            try:
                v = tab.eval(forms.value_js(p["uid"]))
            except CDPError:
                continue
            if v in (None, ""):
                p["result"] = "not kept"
                lost += 1
    return lost


def _workday_page(tab) -> bool:
    """A real Workday page (its progress bar, page header or sign-in markers); otherwise the generic flow runs."""
    from . import workday
    try:
        st = workday.state(tab)
    except (CDPError, SubmitRefused):
        return False
    return isinstance(st, dict) and workday.step_of(st) != "unknown"


def fill_tab(tab, item: dict, answers: dict, q: dict | None = None, max_steps: int = 6, store=None, sleep=time.sleep) -> dict:
    """Fill whatever is open in `tab`. Returns {verdict, reasons, notes, filled, fields, steps, final_url, account_secret_name}."""
    url = item.get("apply_url") or item.get("url") or ""
    q = q or quirks.for_url(url, item.get("ats"))
    tab.next_re = quirks.next_re(q)
    ctx = {"country": item.get("country"), "company": item.get("company"), "source_label": item.get("source_label"),
           "pay_range": item.get("pay_range")}
    files = {k: v for k, v in (item.get("files") or {}).items() if v and Path(v).is_file()}
    if q.get("ats") == "workday" and _workday_page(tab):
        from . import workday
        from ..profile import load
        r = workday.drive(tab, {**item, "files": files}, answers, item.get("_record") or load().record, q, store,
                          live_pass=item.get("_live_pass"), sleep=sleep)
        if q.get("notes") and r["verdict"] != "Blocked":
            r["notes"].append(q["notes"])
        try:
            r["final_url"] = tab.url()
        except CDPError:
            r["final_url"] = url
        return r
    filled = fields = steps = 0
    notes: list[str] = []
    secret = None
    page = read(tab)
    target = quirks.iframe_target(page.get("frames") or [], q)
    if target and target != page.get("url") and (q.get("open_iframe_directly") or not page["fields"]):
        tab.goto(target)
        tab.eval(forms.GUARD_JS)
        page = read(tab)
    verdict, reasons = "Needs you", []
    while True:
        steps += 1
        if steps > 1 and not page["fields"] and any(forms.FINAL_RE.search(b) for b in page.get("buttons") or []):
            verdict, reasons = "Just Submit", []  # the Review page of a multi-step form
            tab.review_seen = True
            break
        if guard.REVIEW_TEXT_RE.search(page.get("text") or ""):
            tab.review_seen = True
        st = forms.assess(page, q)
        if st:
            verdict, reason, kind = st
            reasons = [reason]
            if kind == "login":
                verdict, reasons, secret = accounts.account_step(tab, item, answers, q.get("ats") or "", store)
            break
        plan = forms.plan_fill(page["fields"], answers, ctx, files)
        filled += apply_plan(tab, plan, sleep)
        filled -= read_back(tab, plan)
        fields += len(plan)
        for n in forms.submit_notes(page, q):
            if n not in notes:
                notes.append(n)
        if item.get("_live_pass"):
            try:
                item["_live_pass"](tab)
                plan = forms.plan_fill(read(tab)["fields"], answers, ctx, files)  # what is still empty after the live answers
            except (CDPError, OSError, ValueError) as e:
                notes.append(f"live answers skipped: {str(e)[:80]}")
        verdict, reasons = forms.outcome(plan, None)
        if verdict == "Just Submit" and q.get("multi_step") and steps < max_steps:
            nxt = tab.eval("{" + forms.NEXT_JS + f"({json.dumps(tab.next_re.pattern)})" + "}")
            if nxt:
                try:
                    guard.check_nav(nxt, {**page, "review": bool(guard.REVIEW_TEXT_RE.search(page.get("text") or ""))},
                                    bool(getattr(tab, "review_seen", False)), tab.next_re)
                    clicked = tab.click('[data-cb-next="1"]')
                except SubmitRefused as e:
                    reasons = [str(e)]
                    break
                if clicked != "ok":
                    verdict, reasons = "Needs you", [f"could not press '{nxt}' ({clicked}): press it yourself, then run refill"]
                    break
                sleep(1.5)
                tab.wait_ready(20)
                tab.eval(forms.GUARD_JS)
                new = read(tab)
                if _sig(new) == _sig(page) and new.get("url") == page.get("url"):
                    verdict, reasons = "Needs you", [f"the page did not move past '{nxt}': check the fields marked in red"]
                    break
                page = new
                continue
        break
    if q.get("notes") and verdict != "Blocked":
        notes.append(q["notes"])
    try:
        final_url = tab.url()
    except CDPError:
        final_url = url
    return {"verdict": verdict, "reasons": reasons, "notes": notes, "filled": max(filled, 0), "fields": fields,
            "steps": steps, "final_url": final_url, "account_secret_name": secret}


def fill_one(browser, item: dict, answers: dict, log_path: Path | None = None, progress=None, max_steps: int = 6,
             store=None, reuse_tab=None) -> dict:
    url = item.get("apply_url") or item.get("url") or ""
    base = {"id": item.get("id"), "company": item.get("company"), "title": item.get("title"), "url": url}
    route = routes.pick_route(item)
    if route != "online":
        res = {**base, "route": route, "verdict": "Needs you", "ats": "", "tab": None, "filled": 0, "fields": 0, "notes": [],
               "reasons": [f"{route.replace('_', ' ')} application: make the kit with `callback fill kit {item.get('id')}`"],
               "quirk": ""}
        _record(res, log_path, progress)
        return res
    direct = forms.greenhouse_direct(url)
    if direct:
        url = direct
    from .workday import apply_url
    url = apply_url(url)
    q = quirks.for_url(url, item.get("ats"))
    tab = reuse_tab
    try:
        if tab is None:
            tab = browser.new_tab("about:blank")
            tab.goto(url, wait=40 if q.get("slow_pages") else 20)
        tab.eval(forms.GUARD_JS)
        r = fill_tab(tab, {**item, "apply_url": url}, answers, q, max_steps, store)
        if recover.crashed(tab):
            raise CDPError("Page crashed")
        try:
            tab.set_title_prefix(f"[{r['verdict']}]")
            tab.eval("window.__callbackHandedOver = true")
        except CDPError:
            pass
        browser.ours.discard(tab.session)
        res = {**base, "url": url, "route": "online", "ats": q.get("ats") or item.get("ats") or "", "tab": tab.target_id,
               "quirk": q.get("notes", ""), **r}
    except (CDPError, OSError, ValueError) as e:
        crash = recover.is_crash(e) or (tab is not None and recover.crashed(tab))
        res = {**base, "route": "online", "ats": q.get("ats") or "", "verdict": "Needs you" if crash else "Blocked",
               "tab": getattr(tab, "target_id", None), "crashed": crash,
               "reasons": [f"{'tab lost' if crash else 'could not open or read the form'}: {str(e)[:160]}"],
               "notes": [], "filled": 0, "fields": 0, "quirk": ""}
    _record(res, log_path, progress)
    return res


def _record(res: dict, log_path: Path | None, progress) -> None:
    if log_path:
        from . import log
        log(Path(log_path), **{k: res.get(k) for k in ("id", "company", "title", "url", "verdict", "reasons", "filled", "fields", "ats")})
    if progress is not None:
        progress.record(res)
