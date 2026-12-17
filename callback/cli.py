"""Callback command line: one entry point the slash commands call.

    python -m callback <command> [options]      (or scripts/cb <command>)

Every command reads me/ fresh. Nothing here submits an application, ticks a consent box or sends a
message to anyone but the person, except `outreach send` for items they approved, and only with --go.
If Python cannot run in your AI tool, follow the playbook for the command by hand instead.
"""
from __future__ import annotations

import argparse
import json
import platform
import shutil
import subprocess
import sys
from datetime import date, datetime
from pathlib import Path

from . import __version__, paths

COMMANDS = {
    "init": "Create your me/ folder from the templates (never overwrites)",
    "doctor": "Check what works on this computer: Python, YAML, Chrome, pdftotext, job boards",
    "status": "One table: where every application stands, what needs you, what is due",
    "search": "Find openings from every channel in me/search.yaml",
    "score": "Score the last search and pick the roles worth applying to",
    "tailor": "Make a resume and cover letter for one role, checked and ATS-tested",
    "ats": "Check a resume file for applicant-tracking-system problems",
    "answers": "Answer one screening question from your answer bank",
    "track": "List, add or update tracker rows",
    "dashboard": "Write me/dashboard.html (open it in a browser)",
    "digest": "Write today's digest to me/digest/",
    "daily": "Today's loop: search, score, packs, digest, dashboard (never submits)",
    "fill": "Open ready applications in tabs and fill them; you press Submit",
    "inbox": "Read job email (read-only): confirmations, replies, login codes",
    "notify": "Send today's digest to your own phone or email",
    "schedule": "Run the daily loop on a timer; stop/start is the kill switch",
    "outreach": "Drafts to hiring managers: list, approve, send approved ones (spaced, capped)",
    "interview": "One-page interview sheet for a tracked role",
    "replies": "Sort job email by what to do next",
    "offer": "Compare offers from a YAML file",
    "network": "Agencies, unions, events and people for your field",
    "pace": "This week's target and progress",
    "measure": "Reply rate by source, lane and tier",
}


def out(text: str = "") -> None:
    print(text)


def need_me() -> bool:
    if not paths.me("progress.md").is_file() and not paths.me("record.md").is_file():
        out("No me/ folder yet. Run: python3 -m callback init   (or type /onboard in your AI tool)")
        return False
    return True


def run_dir() -> Path:
    d = paths.me("runs", date.today().isoformat())
    d.mkdir(parents=True, exist_ok=True)
    return d


def latest(name: str) -> Path | None:
    base = paths.me("runs")
    found = sorted(base.glob(f"*/{name}")) if base.is_dir() else []
    return found[-1] if found else None


def md_table(rows: list[dict], cols: list[tuple[str, str]]) -> str:
    t = ["| " + " | ".join(h for h, _ in cols) + " |", "|" + "---|" * len(cols)]
    for r in rows:
        t.append("| " + " | ".join(str(("" if r.get(k) is None else r.get(k, "")) if not isinstance(r.get(k), list) else "; ".join(r.get(k)))
                                     .replace("|", "/").replace("\n", " ")[:90] for _, k in cols) + " |")
    return "\n".join(t)


# ---------------------------------------------------------------- commands

def cmd_init(a) -> int:
    r = subprocess.run([sys.executable, str(paths.ROOT / "scripts" / "init_me.py")], cwd=paths.ROOT)
    return r.returncode


def cmd_doctor(a) -> int:
    from .build import find_chrome
    from .sources import jobspy_boards
    from . import yamlite
    try:
        import yaml  # noqa: F401
        y = "yes (PyYAML)"
    except ImportError:
        y = "built-in reader (fine; pip install pyyaml for odd files)"
    rows = [
        ("Python", sys.version.split()[0], "ok" if sys.version_info >= (3, 9) else "needs 3.9 or newer"),
        ("me/ folder", str(paths.me_dir()), "ok" if paths.me_dir().is_dir() else "run: python3 -m callback init"),
        ("YAML", y, "ok"),
        ("Chrome or Edge (PDFs, tab fill)", find_chrome() or "not found", "ok" if find_chrome() else "PDFs: print from the .html file instead"),
        ("pdftotext (PDF read-back)", shutil.which("pdftotext") or "not found", "ok" if shutil.which("pdftotext") else "optional: install poppler"),
        ("python-jobspy (Indeed, LinkedIn...)", "yes" if jobspy_boards.available() else "not installed", "optional: pip install python-jobspy"),
        ("Kill switch", "ON" if paths.is_killed() else "off", "python3 -m callback schedule start" if paths.is_killed() else "ok"),
        ("Computer", f"{platform.system()} {platform.release()}", "ok"),
    ]
    out("| Check | Found | Next |\n|---|---|---|")
    for r in rows:
        out(f"| {r[0]} | {r[1]} | {r[2]} |")
    return 0


def _profile():
    from .profile import load
    return load()


def cmd_status(a) -> int:
    if not need_me():
        return 1
    from .tracker import open_tracker
    from .notify import due_follow_ups
    from .tools import status_counts
    prof = _profile()
    rows = open_tracker(prof.answers.get("tracker")).rows()
    prog = prof.progress
    out(f"Callback {__version__} · onboarding: {'done' if prog.get('onboarding_finished') in ('yes', 'true') else 'next ' + str(prog.get('next_block', '0'))}"
        f" · kill switch: {'ON' if paths.is_killed() else 'off'}")
    c = status_counts(rows)
    out("")
    out("| Status | Count |\n|---|---|")
    for k, v in sorted(c.items(), key=lambda kv: -kv[1]):
        out(f"| {k} | {v} |")
    needs = [r for r in rows if r.get("status") == "needs_you" or r.get("needs_you")]
    fu = due_follow_ups(rows)
    out("\nNeeds you:" if needs else "\nNeeds you: nothing.")
    for r in needs:
        out(f"- #{r['id']} {r['company']}, {r['title']}: {r.get('needs_you') or 'finish the form'}")
    out("Follow-ups due:" if fu else "Follow-ups due: none.")
    for r in fu:
        out(f"- #{r['id']} {r['company']}, {r['title']} (sent {r.get('submitted_at', '')[:10]})")
    return 0


def search_config(prof) -> dict:
    """me/search.yaml, with gaps filled from answers.yaml (titles from goal.target_work, places from places)."""
    import re as _re
    cfg = dict(prof.search or {})
    if not cfg.get("families"):
        tw = (prof.answers.get("goal") or {}).get("target_work") or []
        items = tw if isinstance(tw, list) else [tw]
        titles = []
        for it in items:
            it = _re.split(r",?\s*\b(?:ideally|preferably|especially|mainly)\b", str(it), flags=_re.I)[0]
            titles += [t.strip(" .") for t in _re.split(r"\s*(?:,|/|\bor\b|\band\b)\s*", it) if t.strip(" .")]
        cfg["families"] = [{"name": t, "titles": [t]} for t in titles]
    if not any((p or {}).get("label") or (p or {}).get("center") for p in cfg.get("places") or []):
        pl = prof.answers.get("places") or {}
        countries = pl.get("countries") or []
        cities = pl.get("regions_cities") or []
        cfg["places"] = [{"label": c, "center": c, "country": (countries or [""])[0], "modes": pl.get("modes") or []} for c in cities]
        if not cfg.get("remote") and "remote" in [str(m).lower() for m in pl.get("modes") or []]:
            cfg["remote"] = {"allowed": True, "countries": countries}
    ch = cfg.get("channels") or {}
    if not any(ch.get(k) for k in ("general_boards", "government_banks", "remote_boards", "employer_sites")):
        # nothing chosen yet: a safe default set for the person's countries and modes
        cc = {str(c).upper()[:2].replace("UK", "GB") for c in ((prof.answers.get("places") or {}).get("countries") or [])}
        modes = [str(m).lower() for m in ((prof.answers.get("places") or {}).get("modes") or [])]
        ch = dict(ch)
        ch["government_banks"] = [b for b, c in (("jobbank", "CA"), ("findajob", "GB"), ("usajobs", "US")) if c in cc]
        ch["remote_boards"] = ["remotive", "remoteok", "weworkremotely"] if "remote" in modes else []
        ch["general_boards"] = ["indeed"]
        cfg["channels"] = ch
    return cfg


def cmd_search(a) -> int:
    if not need_me():
        return 1
    from . import http as H, dedupe
    from .sources import run_all
    prof = _profile()
    cfg = prof.search or {}
    if not (cfg.get("families") or (prof.answers.get("goal") or {}).get("target_work")):
        out("Your search has no job titles yet. Finish Block 2 and 3 of /onboard (or fill me/search.yaml families).")
        return 1
    cfg = search_config(prof)
    http = H.Http(max_requests=a.max_requests)
    say = (lambda m: print("  " + m, file=sys.stderr)) if not a.quiet else None
    rows, report = run_all(cfg, http, pasted_dir=paths.me("pasted"), max_terms=a.terms,
                           only=a.only.split(",") if a.only else None, progress=say)
    rows = dedupe.dedupe(rows)
    d = run_dir()
    (d / "raw.json").write_text(json.dumps(rows, indent=1))
    (d / "sources.json").write_text(json.dumps(report, indent=1))
    out(f"Found {len(rows)} openings after removing duplicates. Saved to {d / 'raw.json'}.\n")
    out("| Source | Status | Seen | Matched your titles | Note |\n|---|---|---|---|---|")
    for name, r in report.items():
        out(f"| {name} | {r.get('status')} | {r.get('found', 0)} | {r.get('kept', 0)} | {str(r.get('note', ''))[:70]} |")
    out("\nNext: python3 -m callback score")
    return 0


def cmd_score(a) -> int:
    if not need_me():
        return 1
    from .score import effective_policy, score_all
    from .select import select
    from .tracker import open_tracker
    prof = _profile()
    src = Path(a.file) if a.file else latest("raw.json")
    if not src or not src.is_file():
        out("No search results yet. Run: python3 -m callback search")
        return 1
    jobs = json.loads(src.read_text())
    pol = effective_policy(prof.policy, prof.search, prof.answers, prof.skills())
    kept, dropped = score_all(jobs, pol)
    tr = open_tracker(prof.answers.get("tracker"))
    picked = select(kept, pol, tr.rows())
    d = src.parent
    (d / "scored.json").write_text(json.dumps(kept, indent=1))
    (d / "dropped.json").write_text(json.dumps(dropped, indent=1))
    (d / "selected.json").write_text(json.dumps(picked, indent=1))
    added = tr.add(picked) if not a.no_track else []
    ids = {r["dedupe_key"]: r["id"] for r in tr.rows()}
    for p in picked:
        p["id"] = ids.get(p.get("dedupe_key"), "")
    (d / "selected.json").write_text(json.dumps(picked, indent=1))
    out(f"Scored {len(kept)}, dropped {len(dropped)} (deal breakers, blocklist, off-area or under your pay floor). "
        f"Picked {len(picked)}; {len(added)} new in the tracker.\n")
    out(md_table(picked, [("#", "id"), ("Fit", "fit_score"), ("Employer", "company"), ("Role", "title"),
                          ("Place", "location"), ("Pay", "pay"), ("Posted", "posted_at"), ("Why", "fit_reasons")]))
    if a.show_dropped and dropped:
        out("\nDropped:\n" + md_table(dropped[:30], [("Employer", "company"), ("Role", "title"), ("Why", "fit_reasons")]))
    out("\nNext: python3 -m callback tailor <#>   (one role at a time)")
    return 0


def _find_job(rid: str) -> dict | None:
    from .tracker import open_tracker
    prof = _profile()
    row = open_tracker(prof.answers.get("tracker")).get(rid)
    if not row:
        return None
    job = {"id": row["id"], "company": row["company"], "title": row["title"], "url": row["url"],
           "apply_url": row.get("apply_route"), "ats": row.get("ats"), "dedupe_key": row.get("dedupe_key"),
           "country": row.get("country"), "description": ""}
    for f in sorted(paths.me("runs").glob("*/selected.json"), reverse=True) if paths.me("runs").is_dir() else []:
        for j in json.loads(f.read_text()):
            if j.get("dedupe_key") == row.get("dedupe_key"):
                job["description"] = j.get("description", "")
                break
        if job["description"]:
            break
    pf = paths.me("packs", rid, "posting.txt")
    if not job["description"] and pf.is_file():
        job["description"] = pf.read_text()
    return job


def cmd_tailor(a) -> int:
    if not need_me():
        return 1
    from .build import tailor
    from .tools import load_pack
    from .tracker import open_tracker
    prof = _profile()
    if not prof.record.jobs and not prof.record.titles_held:
        out("Your record is empty. Finish Block 4 of /onboard (or /record) first; Callback only writes what your record says.")
        return 1
    job = _find_job(a.id)
    if not job:
        out(f"No tracker row #{a.id}. See them with: python3 -m callback track")
        return 1
    if a.posting:
        job["description"] = Path(a.posting).read_text()
    if not job["description"]:
        out("No posting text for this role. Paste it into a file and run: python3 -m callback tailor "
            f"{a.id} --posting <file>")
        return 1
    field = (prof.answers.get("field") or {}).get("pack") or (prof.answers.get("goal") or {}).get("field_pack")
    pack = load_pack(field) if field else {}
    kw = list((pack.get("keyword_weights") or {}).keys())
    res = tailor(prof, job, paths.me("packs", a.id), research_line=a.research or "", pack_keywords=kw,
                 make_pdf=not a.no_pdf)
    tr = open_tracker(prof.answers.get("tracker"))
    tr.update(a.id, status="ready" if res["ready"] else "packed", ats_score=res.get("ats_score") or "",
              resume_file=res["files"].get("resume", ""), cover_file=res["files"].get("cover", ""),
              keyword_coverage=(res.get("keywords") or {}).get("coverage", "") if isinstance(res.get("keywords"), dict) else "")
    d = res["dir"]
    out(f"Pack for #{a.id}: {job['title']} at {job['company']} -> {d}")
    out(f"- Claims check: {'all lines trace to your record' if not res['claims_errors'] else str(res['claims_errors']) + ' problem(s), see claims.md'}")
    out(f"- ATS check: {'PASS' if res['ats_pass'] else 'FAIL'} (structure {res.get('ats_score')}/100), see ats.txt")
    out(f"- PDF: {'made' if res['pdf'] else 'not made: ' + res['pdf_note']}")
    out(f"- Cover letter: {res['cover_words']} words (cover.md)")
    out("Ready to send." if res["ready"] else "Not ready: fix what claims.md or ats.txt shows, then run tailor again.")
    return 0 if res["ready"] else 2


def cmd_ats(a) -> int:
    from .ats import main
    return main([a.file] + (["--template"] if a.template else []))


def cmd_answers(a) -> int:
    from .answers import answer
    prof = _profile()
    r = answer(a.question, prof.answers, {"country": a.country}, a.kind, a.options.split("|") if a.options else None)
    out(json.dumps(r, indent=1, default=str))
    return 0


def cmd_track(a) -> int:
    if not need_me():
        return 1
    from .tracker import open_tracker
    prof = _profile()
    tr = open_tracker(prof.answers.get("tracker"))
    if a.action == "list":
        rows = tr.rows()
        if a.status:
            rows = [r for r in rows if r.get("status") == a.status]
        out(md_table(rows, [("#", "id"), ("Employer", "company"), ("Role", "title"), ("Fit", "fit_score"),
                            ("Status", "status"), ("Proof", "evidence_ref")]) if rows else "No rows yet.")
        return 0
    if a.action == "add":
        added = tr.add([{"company": a.company, "title": a.title, "url": a.url or "", "source": a.source or "manual"}])
        out(f"Added #{added[0]['id']}." if added else "Already tracked.")
        return 0
    changes = dict(kv.split("=", 1) for kv in a.set or [])
    try:
        r = tr.update(a.id, **changes)
    except (KeyError, ValueError) as e:
        out(str(e).strip("'"))
        return 1
    out(f"#{r['id']} {r['company']}, {r['title']}: {r['status']}")
    return 0


def cmd_dashboard(a) -> int:
    if not need_me():
        return 1
    from . import dashboard
    from .tracker import open_tracker
    prof = _profile()
    p = dashboard.write(open_tracker(prof.answers.get("tracker")).rows(), dashboard.latest_matches(), prof.name)
    out(f"Dashboard: {p}")
    if a.open:
        subprocess.run(["open" if platform.system() == "Darwin" else "xdg-open", str(p)], capture_output=True)
    return 0


def cmd_digest(a) -> int:
    if not need_me():
        return 1
    from . import notify, dashboard
    from .tracker import open_tracker
    prof = _profile()
    text = notify.digest(open_tracker(prof.answers.get("tracker")).rows(), dashboard.latest_matches())
    p = notify.write_digest(text)
    out(text if a.print else f"Digest: {p}")
    return 0


def cmd_daily(a) -> int:
    if paths.is_killed():
        out("Stopped: the kill switch is on. python3 -m callback schedule start turns it back on.")
        return 0
    if not need_me():
        return 1
    steps = [("search", cmd_search), ("score", cmd_score)]
    ns = argparse.Namespace(max_requests=a.max_requests, terms=a.terms, only=None, quiet=a.scheduled, file=None,
                            no_track=False, show_dropped=False)
    for name, fn in steps:
        out(f"\n## {name}\n")
        if fn(ns) != 0:
            out(f"Stopped at {name}.")
            break
    if a.packs:
        sel = latest("selected.json")
        for j in (json.loads(sel.read_text()) if sel else [])[: a.packs]:
            if j.get("id"):
                out(f"\n## tailor #{j['id']}\n")
                cmd_tailor(argparse.Namespace(id=j["id"], posting=None, research=None, no_pdf=False))
    cmd_digest(argparse.Namespace(print=False))
    cmd_dashboard(argparse.Namespace(open=False))
    if a.scheduled:
        from . import notify
        prof = _profile()
        ch = (prof.answers.get("preferences") or {}).get("alert_channels") or []
        sel = latest("selected.json")
        n = len(json.loads(sel.read_text())) if sel else 0
        notify.send("Callback: today's matches", f"{n} new matches. Open me/dashboard.html.", ch if isinstance(ch, list) else [ch])
    return 0


def cmd_fill(a) -> int:
    if not need_me():
        return 1
    from . import fill
    from .tracker import open_tracker
    prof = _profile()
    if not prof.permission("L4") and not a.yes:
        out("Tab filling is level L4 and you have not turned it on (Block 8). Use the apply sheet instead, or rerun with --yes "
            "after saying yes to L4.")
        return 1
    tr = open_tracker(prof.answers.get("tracker"))
    ids = a.ids or [r["id"] for r in tr.rows() if r.get("status") == "ready"]
    items = []
    for i in ids[: a.max]:
        r = tr.get(i)
        if not r:
            continue
        pk = paths.me("packs", i)
        files = {"resume": str(pk / r["resume_file"]) if r.get("resume_file") else str(pk / "resume.pdf"),
                 "cover": str(pk / r["cover_file"]) if r.get("cover_file") else str(pk / "cover.pdf")}
        items.append({**r, "apply_url": r.get("apply_route") or r.get("url"), "files": files})
    if not items:
        out("Nothing ready to fill. Make packs first: python3 -m callback tailor <#>")
        return 0
    results = fill.run_fill(prof.answers, items, headless=a.headless)
    for r in results:
        status = {"Just Submit": "ready", "Needs you": "needs_you", "Blocked": "blocked"}[r["verdict"]]
        tr.update(r["id"], status=status, needs_you="; ".join(r["reasons"]))
    out(fill.table(results))
    out("\nCallback never presses Submit. Check each tab, then press it yourself. Then: python3 -m callback track update <#> --set status=submitted")
    return 0


def cmd_inbox(a) -> int:
    if not need_me():
        return 1
    from . import inbox
    from .tracker import open_tracker
    prof = _profile()
    try:
        msgs = (inbox.from_imap(a.days) if a.source == "imap" else inbox.from_gmail(a.days) if a.source == "gmail"
                else inbox.from_eml_dir(Path(a.dir) if a.dir else paths.me("inbox")))
    except RuntimeError as e:
        out(str(e))
        return 1
    res = inbox.sync(msgs, open_tracker(prof.answers.get("tracker")))
    if not res:
        out("No job email found.")
        return 0
    out(md_table(res, [("Kind", "kind"), ("Employer", "company"), ("Subject", "subject"), ("Date", "date"), ("Code", "code")]))
    return 0


def cmd_notify(a) -> int:
    from . import notify
    prof = _profile()
    p = latest_digest()
    if not p:
        out("No digest yet. Run: python3 -m callback digest")
        return 1
    ch = a.channel or (prof.answers.get("preferences") or {}).get("alert_channels") or []
    out(json.dumps(notify.send("Callback digest", p.read_text(), ch if isinstance(ch, list) else [ch])))
    return 0


def latest_digest() -> Path | None:
    d = paths.me("digest")
    f = sorted(d.glob("*.md")) if d.is_dir() else []
    return f[-1] if f else None


def cmd_schedule(a) -> int:
    from . import schedule
    if a.action == "plan":
        p = schedule.plan(a.hour, a.minute)
        out(f"{p['os']}: {p['kind']}" + (f" at {p['path']}" if p.get("path") else ""))
        out(p["content"])
        return 0
    if a.action == "install":
        prof = _profile()
        if not prof.permission("L5") and not a.yes:
            out("Running on a timer is level L5 and is off (Block 8). Say yes to L5 first, then rerun with --yes.")
            return 1
        out(schedule.install(a.hour, a.minute))
        return 0
    if a.action == "remove":
        out(schedule.remove())
        return 0
    out(schedule.stop() if a.action == "stop" else schedule.start())
    return 0


def cmd_outreach(a) -> int:
    from . import outreach
    prof = _profile()
    if a.action == "list":
        items = outreach.load()
        out(md_table(items, [("#", "id"), ("To", "to"), ("Channel", "channel"), ("Subject", "subject"), ("Status", "status")])
            if items else "No drafts yet.")
    elif a.action == "draft":
        it = outreach.add_draft(a.to, a.subject, Path(a.body).read_text() if a.body and Path(a.body).is_file() else (a.body or ""),
                                a.channel, a.job or "")
        out(f"Draft #{it['id']} saved. It sends only after: python3 -m callback outreach approve {it['id']}")
    elif a.action == "approve":
        out(f"Approved: {', '.join(i['id'] for i in outreach.approve(a.ids)) or 'none (only drafts can be approved)'}")
    else:
        for line in outreach.run(prof.policy, prof.answers, dry_run=not a.go):
            out(line)
    return 0


def cmd_interview(a) -> int:
    from .tools import interview_sheet, load_pack
    prof = _profile()
    job = _find_job(a.id)
    if not job:
        out(f"No tracker row #{a.id}.")
        return 1
    field = (prof.answers.get("field") or {}).get("pack")
    topics = (load_pack(field).get("interview_topics") or []) if field else []
    text = interview_sheet(prof, job, [t if isinstance(t, str) else str(t) for t in topics])
    p = paths.me("packs", a.id, "interview.md")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    out(text)
    return 0


def cmd_replies(a) -> int:
    from . import inbox
    from .tools import sort_replies
    msgs = inbox.from_eml_dir(Path(a.dir) if a.dir else paths.me("inbox"))
    rows = sort_replies(msgs)
    out(md_table(rows, [("Kind", "kind"), ("From", "from"), ("Subject", "subject"), ("Do next", "action")]) if rows else "No replies found.")
    return 0


def cmd_offer(a) -> int:
    from . import yamlite
    from .tools import offer_compare
    data = yamlite.load_file(Path(a.file))
    table, _ = offer_compare(data.get("offers") or [], float(data.get("hours_per_week") or 40))
    out(table)
    return 0


def cmd_network(a) -> int:
    from .tools import load_pack, network_list
    prof = _profile()
    field = (prof.answers.get("field") or {}).get("pack")
    out(network_list(prof, load_pack(field) if field else {}))
    return 0


def cmd_pace(a) -> int:
    from .tools import pace
    from .tracker import open_tracker
    prof = _profile()
    out(pace(open_tracker(prof.answers.get("tracker")).rows(), prof.answers))
    return 0


def cmd_measure(a) -> int:
    from .tools import measure
    from .tracker import open_tracker
    prof = _profile()
    m = prof.policy.get("measure") or {}
    out(measure(open_tracker(prof.answers.get("tracker")).rows(), mature_days=int(m.get("mature_business_days") or 10),
                min_n=int(m.get("min_n_to_steer") or 20)))
    return 0


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="callback", description="Callback job search. Commands:\n" +
                                 "\n".join(f"  {k:<10} {v}" for k, v in COMMANDS.items()),
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--version", action="version", version=f"callback {__version__}")
    sub = ap.add_subparsers(dest="cmd")
    for name in COMMANDS:
        sub.add_parser(name, help=COMMANDS[name])
    p = sub.choices
    p["search"].add_argument("--max-requests", type=int, default=150)
    p["search"].add_argument("--terms", type=int, default=4)
    p["search"].add_argument("--only", help="comma list of sources")
    p["search"].add_argument("--quiet", action="store_true")
    p["score"].add_argument("--file")
    p["score"].add_argument("--no-track", action="store_true")
    p["score"].add_argument("--show-dropped", action="store_true")
    p["tailor"].add_argument("id")
    p["tailor"].add_argument("--posting", help="file with the posting text")
    p["tailor"].add_argument("--research", help="one cited line about the employer")
    p["tailor"].add_argument("--no-pdf", action="store_true")
    p["ats"].add_argument("file")
    p["ats"].add_argument("--template", action="store_true")
    p["answers"].add_argument("question")
    p["answers"].add_argument("--kind", default="text")
    p["answers"].add_argument("--options", help="options separated by |")
    p["answers"].add_argument("--country")
    p["track"].add_argument("action", choices=["list", "add", "update"], nargs="?", default="list")
    p["track"].add_argument("id", nargs="?")
    p["track"].add_argument("--status")
    p["track"].add_argument("--company")
    p["track"].add_argument("--title")
    p["track"].add_argument("--url")
    p["track"].add_argument("--source")
    p["track"].add_argument("--set", nargs="*", help="field=value pairs")
    p["dashboard"].add_argument("--open", action="store_true")
    p["digest"].add_argument("--print", action="store_true")
    p["daily"].add_argument("--scheduled", action="store_true")
    p["daily"].add_argument("--packs", type=int, default=0, help="also make packs for the top N")
    p["daily"].add_argument("--max-requests", type=int, default=150)
    p["daily"].add_argument("--terms", type=int, default=4)
    p["fill"].add_argument("ids", nargs="*")
    p["fill"].add_argument("--max", type=int, default=5)
    p["fill"].add_argument("--headless", action="store_true")
    p["fill"].add_argument("--yes", action="store_true")
    p["inbox"].add_argument("--source", choices=["files", "imap", "gmail"], default="files")
    p["inbox"].add_argument("--dir")
    p["inbox"].add_argument("--days", type=int, default=14)
    p["notify"].add_argument("--channel", nargs="*")
    p["schedule"].add_argument("action", choices=["plan", "install", "remove", "stop", "start"], nargs="?", default="plan")
    p["schedule"].add_argument("--hour", type=int, default=7)
    p["schedule"].add_argument("--minute", type=int, default=0)
    p["schedule"].add_argument("--yes", action="store_true")
    p["outreach"].add_argument("action", choices=["list", "draft", "approve", "send"], nargs="?", default="list")
    p["outreach"].add_argument("ids", nargs="*")
    p["outreach"].add_argument("--to")
    p["outreach"].add_argument("--subject", default="")
    p["outreach"].add_argument("--body")
    p["outreach"].add_argument("--channel", default="email")
    p["outreach"].add_argument("--job")
    p["outreach"].add_argument("--go", action="store_true", help="really send (otherwise a dry run)")
    p["interview"].add_argument("id")
    p["replies"].add_argument("--dir")
    p["offer"].add_argument("file")
    return ap


def main(argv=None) -> int:
    ap = build_parser()
    a = ap.parse_args(argv)
    if not a.cmd:
        ap.print_help()
        return 0
    if a.cmd == "track" and a.action == "update" and not a.id:
        out("Which row? python3 -m callback track update <#> --set status=submitted")
        return 1
    fn = globals()["cmd_" + a.cmd]
    try:
        return fn(a) or 0
    except KeyboardInterrupt:
        out("Stopped.")
        return 130
    except Exception as e:  # noqa: BLE001
        out(f"Something went wrong in '{a.cmd}': {type(e).__name__}: {e}")
        out("Your files in me/ are unchanged unless a step above said Saved. Try `python3 -m callback doctor`, "
            "or follow the playbook for this command by hand.")
        if paths.ROOT.joinpath(".debug").exists():
            raise
        return 1
