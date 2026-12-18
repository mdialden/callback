"""`python3 -m callback fill ...` (wired from callback/cli.py).

    fill [ids] [--max N] [--headless] [--yes]   open and fill tabs for ready roles (L4); you press Submit
    fill refill [ids]                           reopen tabs that were closed or lost, from the progress log
    fill status                                 the latest state per role (Just Submit / Needs you / Blocked)
    fill kit <id> [--route R]                   apply sheet + email draft / call script / walk-in kit / paper prep
    fill done <id>                              mark a tab as submitted in the progress log
    fill accounts                               which password manager Callback can save account passwords to
    fill route [ids] [--url U]                  how each role is applied to, by its form system, and why
    fill jobbank [ids]                          Job Bank postings at the slow government pace: how-to-apply emails
                                                become email drafts; one Direct Apply staged at a time
    fill tab <id> [--port 9222]                 the tabs method: a new tab, filled, every field dumped (tabs_cli.py)
    fill dump|set|file|text|secret|nav|opts|indeed-check   work on one open tab (tabs_cli.py)
"""
from __future__ import annotations

import argparse
from pathlib import Path

from .. import paths

from .tabs_cli import TAB_ACTIONS

ACTIONS = ("run", "refill", "status", "kit", "done", "accounts", "route", "jobbank") + TAB_ACTIONS


def add_arguments(p: argparse.ArgumentParser) -> None:
    p.add_argument("args", nargs="*", help="[run|refill|status|kit|done|accounts] then role ids")
    p.add_argument("--max", type=int, default=5)
    p.add_argument("--headless", action="store_true")
    p.add_argument("--yes", action="store_true", help="you said yes to L4 (browser) in this session")
    p.add_argument("--route", choices=["online", "email", "phone", "walk_in", "paper", "agency"])
    p.add_argument("--port", type=int, help="debugging port of the browser to use (default CALLBACK_CDP_PORT or 9333)")
    p.add_argument("--page", help="tab id or URL part of one page in the default context")
    p.add_argument("--url", help="fill tab: the application link, when the role is not in the tracker")
    p.add_argument("--resume", help="fill tab: resume file (default: the pack's)")
    p.add_argument("--cover", help="fill tab: cover letter file (default: the pack's)")
    p.add_argument("--answers", help="fill live: answers file written by the agent for the questions file")
    p.add_argument("--no-live", action="store_true", help="fill tab / run: skip the live AI answers pass")
    p.add_argument("--max-tabs", type=int, help="most tabs left open for you at once (default 6, CALLBACK_MAX_TABS)")
    p.add_argument("--retries", type=int, default=2, help="reopen a crashed or closed tab this many times")
    p.add_argument("--force", action="store_true", help="fill tab: open a tab even where the route says your own browser")


def _split(args: list[str]) -> tuple[str, list[str]]:
    if args and args[0] in ACTIONS:
        return args[0], args[1:]
    return "run", list(args)


def _files(pk: Path, row: dict) -> dict:
    return {"resume": str(pk / (row.get("resume_file") or "resume.pdf")), "cover": str(pk / (row.get("cover_file") or "cover.pdf"))}


def _item(row: dict) -> dict:
    pk = paths.me("packs", str(row.get("id")))
    return {**row, "apply_url": row.get("apply_route") or row.get("url"), "files": _files(pk, row)}


def main(a: argparse.Namespace, out=print) -> int:
    from .. import fill
    from ..profile import load
    from ..tracker import open_tracker
    from .progress import Progress

    action, ids = _split(getattr(a, "args", None) or getattr(a, "ids", None) or [])
    if action in TAB_ACTIONS:
        from .tabs_cli import run
        return run(action, ids, a, out)
    prof = load()
    tr = open_tracker(prof.answers.get("tracker"))
    prog = Progress()
    guidance = prof.guidance

    if action == "status":
        if not prog.md.is_file():
            out("No fill session today yet.")
            return 0
        out(prog.md.read_text(encoding="utf-8"))
        return 0

    if action == "accounts":
        from . import vault
        have = vault.available()
        want = (prof.answers.get("secrets") or {}).get("password_manager") or "not set"
        out(f"Your password manager: {want}. Found here: {', '.join(have) or 'none'}.")
        acc = prof.answers.get("accounts") or {}
        out(f"Account consent: {acc.get('consent') or 'not given'}; families: {', '.join(acc.get('families') or []) or '-'}; "
            f"employers: {', '.join(acc.get('employers') or []) or '-'}.")
        return 0

    if action == "kit":
        from . import routes
        if not ids:
            out("Which role? python3 -m callback fill kit <id>")
            return 1
        for rid in ids:
            row = tr.get(rid)
            if not row:
                out(f"No role {rid} in the tracker.")
                continue
            pk = paths.me("packs", str(rid))
            cover = pk / "cover.md"
            written = routes.write_kit(prof.answers, _item(row), pk / "apply", route=a.route,
                                       files={k: v for k, v in _files(pk, row).items() if Path(v).is_file()},
                                       cover_text=cover.read_text(encoding="utf-8") if cover.is_file() else None, guidance=guidance)
            out(f"#{rid}: " + ", ".join(str(p.relative_to(paths.me_dir())) if p.is_relative_to(paths.me_dir()) else str(p) for p in written))
        out("Callback drafts only. You send the email, make the call, hand in the form and press Submit.")
        return 0

    if action == "route":
        from . import systems
        rows = [r for r in (tr.get(i) for i in ids) if r] if ids else [r for r in tr.rows() if r.get("status") in ("ready", "packed", "needs_you")]
        if a.url:
            rows = [{"id": "link", "url": a.url}]
        if not rows:
            out("No roles to route. Give ids, or --url <link>.")
            return 1
        out("| # | Employer | Role | Route | Why |\n|---|---|---|---|---|")
        for r in rows:
            x = systems.route_for(_item(r) if r.get("id") != "link" else r)
            out(f"| {r.get('id')} | {r.get('company') or ''} | {r.get('title') or ''} | {x['route']} ({x['system'] or '-'}) | {x['why']} |")
        return 0

    if action == "done":
        for rid in ids:
            prog.mark(rid, "Submitted", "you pressed Submit")
        out("Marked. Record proof when the confirmation arrives: python3 -m callback track update <id> --set status=submitted")
        return 0

    if not prof.permission("L4") and not a.yes:
        out("Filling tabs needs level L4 (browser), which is off. Say yes to L4 in Block 8, or use apply sheets: "
            "python3 -m callback fill kit <id>")
        return 1

    if action == "jobbank":
        return _jobbank(a, ids, prof, tr, prog, out)

    if action == "refill":
        by_id = {r["id"]: _item(r) for r in tr.rows()}
        results = fill.refill(prof.answers, by_id, port=a.port, headless=a.headless, progress=prog, ids=ids or None)
        if not results:
            out("Nothing to refill: every tab from today's session is still open.")
            return 0
    else:
        pick = ids or [r["id"] for r in tr.rows() if r.get("status") == "ready"]
        items = [_item(r) for r in (tr.get(i) for i in pick[: a.max]) if r]
        if not getattr(a, "no_live", False):
            from .tabs_cli import live_pass
            for it in items:
                it["_live_pass"] = (lambda x: lambda t: live_pass(t, x, prog, None, lambda *_: None))(it)
        if not items:
            out("Nothing ready to fill. Make packs first: python3 -m callback tailor <id>")
            return 0
        from . import systems
        items, other = systems.split(items)
        routed = [_routed(it, r, prof, guidance) for it, r in other]
        if not items:
            out(fill.table(routed, guidance))
            return 0
        try:
            results = routed + fill.run_fill(prof.answers, items, port=a.port, headless=a.headless, progress=prog,
                                   max_tabs=getattr(a, "max_tabs", None), retries=getattr(a, "retries", 2))
        except RuntimeError as e:
            out(str(e))
            return 1
    status = {"Just Submit": "ready", "Needs you": "needs_you", "Blocked": "blocked"}
    for r in results:
        if r.get("verdict") == "Waiting":
            continue
        changes = {"status": status.get(r["verdict"], "needs_you"), "needs_you": "; ".join(r.get("reasons") or [])}
        if r.get("account_secret_name"):
            changes["account_secret_name"] = r["account_secret_name"]
        try:
            tr.update(str(r["id"]), **changes)
        except Exception:  # noqa: BLE001  (a role filled from a pasted link may not be in the tracker)
            pass
    out(fill.table(results, guidance))
    out(f"\nProgress log: {prog.md}")
    out("Callback never presses Submit. Check each tab, then press it yourself. Then: python3 -m callback fill done <id>")
    return 0


def _routed(item: dict, r: dict, prof, guidance: str) -> dict:
    """A role that is not filled in a tab: write its apply sheet (and kit) and say why."""
    from . import routes, systems
    rid = str(item.get("id"))
    pk = paths.me("packs", rid)
    try:
        route = r["route"] if r["route"] in routes.ROUTES else "online"
        cover = pk / "cover.md"
        routes.write_kit(prof.answers, item, pk / "apply", route=route,
                         files={k: v for k, v in (item.get("files") or {}).items() if Path(v).is_file()},
                         cover_text=cover.read_text(encoding="utf-8") if cover.is_file() else None, guidance=guidance)
        where = f"apply sheet in me/packs/{rid}/apply/"
    except Exception as e:  # noqa: BLE001
        where = f"apply sheet not written ({str(e)[:60]})"
    nxt = {"jobbank": f"run `fill jobbank {rid}`"}.get(r["route"], where)
    return {"id": item.get("id"), "company": item.get("company"), "title": item.get("title"), "verdict": "Needs you",
            "route": r["route"], "reasons": [f"{systems.say(r)}; {nxt}"], "notes": []}


def _jobbank(a, ids, prof, tr, prog, out) -> int:
    """Job Bank postings at the slow pace, in the dedicated browser."""
    import os
    from datetime import date
    from . import jobbank, systems
    if not prof.permission("L4") and not a.yes:
        out("The Job Bank stager uses the browser (L4), which is off. Use the apply sheets: python3 -m callback fill kit <id>")
        return 1
    flag = prog.dir / "jobbank-blocked.txt"
    if flag.is_file() and flag.read_text(encoding="utf-8").startswith(date.today().isoformat()):
        out("Job Bank showed its firewall page earlier today: it is not retried today. " + flag.read_text(encoding="utf-8").strip())
        return 1
    rows = [r for r in (tr.get(i) for i in ids) if r] if ids else [
        r for r in tr.rows() if r.get("status") in ("ready", "packed") and systems.route_for(_item(r))["route"] == "jobbank"]
    if not rows:
        out("No Job Bank roles to stage.")
        return 0
    from . import launch
    from .cdp import Browser
    port = a.port or int(os.environ.get("CALLBACK_CDP_PORT", "9333"))
    launch(port, headless=a.headless)
    b = Browser(port)
    try:
        tab = b.new_tab("about:blank")
        out(f"Job Bank: {len(rows[: a.max])} posting(s), 20 seconds or more apart. Leave the browser alone until it says done.")
        results = jobbank.stage(tab, [_item(r) for r in rows[: a.max]], prof.answers)
    finally:
        b.close()
    for r in results:
        prog.record({**r, "ats": "jobbank"})
        ch = {"needs_you": "; ".join(r.get("reasons") or [])}
        if r.get("apply_route"):
            ch["apply_route"] = r["apply_route"]
        if r.get("verdict") == "Blocked":
            ch["status"] = "blocked"
            prog.dir.mkdir(parents=True, exist_ok=True)
            flag.write_text(f"{date.today().isoformat()} {r['reasons'][0]}\n", encoding="utf-8")
        try:
            tr.update(str(r["id"]), **ch)
        except Exception:  # noqa: BLE001
            pass
    from .. import fill
    out(fill.table(results, prof.guidance))
    out("Callback drafts only: you send each email and press Submit on Job Bank.")
    return 0
