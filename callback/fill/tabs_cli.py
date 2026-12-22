"""`callback fill <tab|dump|set|file|text|secret|nav|opts|indeed-check> ...`: the tabs method (playbook 08).

    fill tab <id> [--url U] [--port 9222]    open a NEW tab in the default context, fill it, dump every field
    fill dump <id|--page P>                  every field: ok / -- (empty) / * required; password values never shown
    fill set <id|--page P> <actions.json | 'JSON'>   targeted fixes by question text (see playbook 08)
    fill file <id|--page P> <label-regex> <path>     set one file input
    fill text <id|--page P> <label-regex> <text-file>  type one long answer from a file
    fill secret <id|--page P> <secret-name>  type a stored password into the visible password fields (never printed)
    fill nav <id|--page P> [button-regex]    press Next / Continue, after the review-step checks
    fill opts <id|--page P> <label-regex>    open one dropdown and list its options (then Escape)
    fill indeed-check <id|--page P>          which resume an Indeed review page will send
    fill next <id|--page P>                  carry on in the role's open tab: fill what is empty, then Save and
                                             Continue up to Review (Workday page by page); never Submit
    fill live <id|--page P> [--answers F]    answer the questions still empty from your record through your AI
                                             (two rounds; with no headless AI it writes a questions file for the
                                             agent, which answers and runs this again with --answers)

<id> is a role id from the tracker (its tab is found from the progress log); --page takes a tab id or a URL
substring and must match exactly one page in the browser's default context.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

from .. import paths
from . import tabs
from .cdp import Browser, CDPError
from .guard import SubmitRefused
from .progress import Progress

TAB_ACTIONS = ("tab", "dump", "set", "file", "text", "secret", "nav", "opts", "indeed-check", "live", "next")


def _browser(a, out) -> Browser | None:
    from . import open_browser
    given = a.port or int(os.environ.get("CALLBACK_CDP_PORT") or 0)
    if given and not tabs.browser_up(given):
        out(f"No browser is listening on port {given}. Open the job-search browser with remote debugging on, then retry.")
        return None
    return Browser(open_browser(a.port, a.headless)[0])


def _tab_for(b: Browser, prog: Progress, ref: str | None, page: str | None):
    if page:
        return tabs.find_page(b, page)
    e = prog.latest().get(str(ref)) if ref else None
    if not e or not e.get("tab"):
        raise CDPError(f"no tab recorded for role {ref}: use --page <tab id or URL part>")
    return tabs.find_page(b, e["tab"])


def _memory(prog: Progress) -> tabs.ReviewMemory:
    return tabs.ReviewMemory(prog.dir / "review-seen.json")


def run(action: str, ids: list[str], a, out=print) -> int:
    prog = Progress()
    b = _browser(a, out)
    if not b:
        return 1
    tab = None
    try:
        if action == "tab":
            return _tab(b, prog, ids, a, out)
        ref = None if a.page else (ids.pop(0) if ids else None)
        tab = _tab_for(b, prog, ref, a.page)
        b.ours.add(tab.session)
        tab.eval("window.__callbackHandedOver = false")  # while a command works on the page, no script may send the form
        mem = _memory(prog)
        if action == "dump":
            rows = tabs.dump(tab)
            tabs.observe(tab, mem)
            out(tabs.report(rows))
            _restate(prog, tab, rows, out)
            return 0 if not tabs.required_empty(rows) else 3
        if action == "set":
            if not ids:
                out("Give the actions: a JSON file or inline JSON list.")
                return 1
            spec = ids[0]
            acts = json.loads(spec if spec.lstrip()[:1] in ("[", "{") else Path(spec).read_text(encoding="utf-8"))
            base = None if spec.lstrip()[:1] in ("[", "{") else Path(spec).parent
            for x in acts if isinstance(acts, list) else [acts]:
                out(f"{x.get('t')} /{x.get('label', '')}/ -> {tabs.act(tab, x, base)}")
            return 0
        if action == "file":
            out(tabs.act(tab, {"t": "file", "label": ids[0], "path": ids[1]}))
            return 0
        if action == "text":
            out(tabs.act(tab, {"t": "text", "label": ids[0], "file": ids[1]}))
            return 0
        if action == "secret":
            from ..profile import load
            from . import vault
            store = vault.store_for(load().answers)
            n = tabs.secret(tab, store.get(ids[0]))
            out(f"filled password fields: {n} (the value is not shown)")
            return 0 if n else 1
        if action == "nav":
            out(tabs.nav(tab, ids[0] if ids else "", mem))
            return 0
        if action == "opts":
            fr, sel = tabs._locate(tab, ids[0], "combo")
            if not fr:
                out("no dropdown with that question")
                return 1
            tabs._click(tab, fr, sel)
            import time
            time.sleep(0.8)
            for _, o in tabs._options(tab):
                out("  " + o["text"])
            tab.press("Escape")
            return 0
        if action == "live":
            e = prog.latest().get(str(ref)) if ref else None
            item = {**(e or {}), "id": ref or (e or {}).get("id") or "adhoc"}
            res = live_pass(tab, item, prog, getattr(a, "answers", None), out)
            rows = tabs.dump(tab)
            _restate(prog, tab, rows, out)
            return 0 if not tabs.required_empty(rows) else 3
        if action == "next":
            return _next(tab, prog, ref, a, out)
        if action == "indeed-check":
            e = prog.latest().get(str(ref)) if ref else None
            want = (e or {}).get("resume") or (ids[0] if ids else "")
            r = tabs.indeed_resume_check(tab, want)
            out(r["say"])
            return 0 if r["ok"] else 3
        return 1
    except (CDPError, SubmitRefused, OSError, ValueError, IndexError) as e:
        out(f"Stopped: {e}")
        return 1
    finally:
        if tab is not None:
            try:
                tab.eval("window.__callbackHandedOver = true", timeout=5)
            except (CDPError, OSError):
                pass
        b.close()


def _next(tab, prog: Progress, ref, a, out) -> int:
    from ..profile import load
    from . import engine, quirks
    prof = load()
    e = prog.latest().get(str(ref)) if ref else None
    item = {**(e or {}), "id": ref or "adhoc"}
    q = quirks.for_url(tab.url(), (e or {}).get("ats"))
    tab.review_seen = _memory(prog).seen(tab.target_id)
    if not getattr(a, "no_live", False):
        item["_live_pass"] = lambda t: live_pass(t, item, prog, None, out)
    r = engine.fill_tab(tab, item, prof.answers, q)
    tabs.observe(tab, _memory(prog))
    verdict = r["verdict"]
    try:
        tab.set_title_prefix(f"[{verdict}]")
    except CDPError:
        pass
    if e:
        prog.record({**e, "verdict": verdict, "reasons": r.get("reasons") or [], "notes": r.get("notes") or []})
    out(f"Role {item['id']}: {verdict}" + (f" on {r.get('step', '').replace('_', ' ')}" if r.get("step") else ""))
    for x in r.get("reasons") or []:
        out("  " + x)
    out("Callback never presses Submit.")
    return 0 if verdict == "Just Submit" else 3


def live_pass(tab, item: dict, prog: Progress, answers_file: str | None, out) -> dict:
    """Run the live-answer pass on one tab and print what it did (callback/fill/live.py)."""
    from ..profile import load
    from . import live
    prof = load()
    rid = str(item.get("id") or "adhoc")
    given = None
    if answers_file:
        data = json.loads(Path(answers_file).read_text(encoding="utf-8"))
        qfile = prog.dir / f"live-{rid}.json"
        texts = {}
        if qfile.is_file():
            texts = {q["id"]: q["q"] for q in json.loads(qfile.read_text(encoding="utf-8")).get("questions") or []}
        given = {}
        for x in data.get("answers") or []:
            if isinstance(x, dict) and x.get("value") is not None:
                given[texts.get(str(x.get("id")), str(x.get("id")))] = {"value": x["value"], "from": x.get("from")}
    res = live.run(tab, item, prof.answers, prof.record, prof.facts, prof.root, given=given,
                   agent_file=prog.dir / f"live-{rid}.json", name=prof.name)
    out(f"Live answers ({res['mode']}): filled {len(res['filled'])}, left {len(res['left'])}.")
    for q, v in res["filled"]:
        out(f"  ok  {q} => {v}")
    for q, why in res["left"]:
        out(f"  --  {q}: {why}")
    for f in res["findings"]:
        out(f"  claims check kept blank: {f['q']} ({'; '.join(f['problems'])[:160]})")
    for n in res["notes"]:
        out(f"  Note: {n}")
    return res


def still_open(reasons: list[str], rows: list[dict]) -> list[str]:
    """Drop a reason about a field the dump now shows as filled (the agent or the page filled it after)."""
    filled = {(r.get("label") or "").strip().lower() for r in rows if str(r.get("value") or "").strip()}
    return [x for x in reasons if x.split(":", 1)[0].strip().lower() not in filled]


def _restate(prog: Progress, tab, rows: list[dict], out) -> None:
    """After a re-check, update the role's status and the tab title from what the page now holds."""
    e = next((e for e in prog.latest().values() if e.get("tab") == tab.target_id), None)
    if not e or e.get("verdict") in ("Blocked", "Submitted"):
        return
    reasons = still_open(e.get("reasons") or [], rows)
    reasons += [f"{(x.get('label') or x.get('kind'))[:80]}: still empty" for x in tabs.required_empty(rows)
                if f"{(x.get('label') or x.get('kind'))[:80]}: still empty" not in reasons]
    verdict = "Needs you" if reasons else "Just Submit"
    if verdict != e.get("verdict") or reasons != e.get("reasons"):
        prog.record({**e, "verdict": verdict, "reasons": reasons, "fields": len(rows)})
        try:
            tab.set_title_prefix(f"[{verdict}]")
        except CDPError:
            pass
        out(f"Role {e.get('id')}: {verdict}" + (f" ({'; '.join(reasons)})" if reasons else ""))


def _tab(b: Browser, prog: Progress, ids: list[str], a, out) -> int:
    from ..profile import load
    from ..tracker import open_tracker
    from . import engine, forms, quirks
    from .cli import _item

    prof = load()
    if not prof.permission("L4") and not a.yes:
        out("Filling tabs needs level L4 (browser). Say yes to L4, or use the apply sheet: callback fill kit <id>")
        return 1
    rid = ids[0] if ids else "adhoc"
    row = open_tracker(prof.answers.get("tracker")).get(rid) if ids else None
    item = _item(row) if row else {"id": rid, "url": a.url, "apply_url": a.url, "files": {}}
    if a.url:
        item["apply_url"] = item["url"] = a.url
    files = dict(item.get("files") or {})
    if a.resume:
        files["resume"] = a.resume
    if a.cover:
        files["cover"] = a.cover
    item["files"] = {k: v for k, v in files.items() if v and Path(v).is_file()}
    url = item.get("apply_url") or item.get("url")
    if not url:
        out(f"No link for role {rid}. Give one with --url.")
        return 1
    url = forms.greenhouse_direct(url) or url
    from .workday import apply_url
    url = apply_url(url)
    q = quirks.for_url(url, item.get("ats"))
    from . import systems
    rt = systems.route_for({**item, "apply_url": url})
    if rt["route"] != systems.TABS and not getattr(a, "force", False):
        out(f"Not a tab for role {rid}: {systems.say(rt)}.")
        out(f"Apply sheet: callback fill kit {rid}. To try a tab anyway (no check is ever bypassed): add --force.")
        return 2
    tab = tabs.open_tab(b, url, wait=40 if q.get("slow_pages") else 25)
    tab.eval(forms.GUARD_JS)
    store = None
    try:
        from . import vault
        store = vault.store_for(prof.answers)
    except Exception:  # noqa: BLE001  (no manager: account steps go to the person)
        pass
    try:  # page markers: a Turnstile or hCaptcha widget means the person's own browser for Submit
        seen = systems.route_for({**item, "apply_url": url}, tab.eval("document.documentElement.outerHTML.slice(0, 300000)") or "")
        if seen["route"] != systems.TABS:
            out(f"Note: {systems.say(seen)}")
    except CDPError:
        pass
    if q.get("ats") == "workday" and not getattr(a, "no_live", False):
        item["_live_pass"] = lambda t: live_pass(t, {**item, "apply_url": url}, prog, None, out)
    r = engine.fill_tab(tab, {**item, "apply_url": url}, prof.answers, q, store=store)
    if r["verdict"] != "Blocked" and not getattr(a, "no_live", False) and q.get("ats") != "workday":
        try:
            lr = live_pass(tab, {**item, "apply_url": url}, prog, None, out)
            r["notes"] = (r.get("notes") or []) + [n for n in lr["notes"] if n not in (r.get("notes") or [])]
        except (CDPError, OSError, ValueError) as e:
            out(f"Live answers skipped: {e}")
    rows = tabs.dump(tab)
    tabs.observe(tab, _memory(prog))
    empty = tabs.required_empty(rows)
    reasons = still_open(r.get("reasons") or [], rows)
    for e in empty:
        line = f"{(e.get('label') or e.get('kind'))[:80]}: still empty"
        if line not in reasons:
            reasons.append(line)
    verdict = r["verdict"] if r["verdict"] == "Blocked" else ("Needs you" if empty or reasons else "Just Submit")
    try:
        tab.set_title_prefix(f"[{verdict}]")
    except CDPError:
        pass
    res = {"id": rid, "company": item.get("company"), "title": item.get("title"), "url": url, "final_url": r.get("final_url"),
           "ats": q.get("ats") or "", "route": "online", "tab": tab.target_id, "verdict": verdict, "reasons": reasons,
           "notes": r.get("notes") or [], "filled": r.get("filled"), "fields": len(rows), "quirk": q.get("notes", "")}
    prog.record(res)
    dump_file = prog.dir / f"dump-{rid}.txt"
    dump_file.write_text(tabs.report(rows) + "\n", encoding="utf-8")
    out(f"Tab {tab.target_id[:8]} for {rid}: {verdict}. Filled {r.get('filled')} by the answer bank; {len(rows)} fields on the page.")
    out(tabs.report(rows))
    if reasons:
        out("Left for you or the agent: " + "; ".join(reasons))
    out(f"Field dump saved: {dump_file.relative_to(paths.me_dir()) if dump_file.is_relative_to(paths.me_dir()) else dump_file}")
    out("Fix the rest with `fill set`, check with `fill dump`. Callback never presses Submit.")
    return 0
