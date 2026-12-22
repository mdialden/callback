"""Callback command line: one entry point the slash commands call.

    callback <command> [options]      (or scripts/cb <command>; scripts\\cb on Windows)

Every command reads me/ fresh. Nothing here submits an application, ticks a consent box or sends a
message to anyone but the person, except `outreach send` for items they approved, and only with --go.
If Python cannot run in your AI tool, follow the playbook for the command by hand instead.
"""
from __future__ import annotations

import argparse
import json
import platform
import os
import re
import shlex
import shutil
import subprocess
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

from . import __version__, hidden, paths

COMMANDS = {
    "next": "The one thing to do now. Tests every setup step for real and gives the next action (--json for AI tools)",
    "essentials": "The three questions a search needs: what work, where, on-site or remote",
    "repair": "Test every part, fix what can be fixed, say the rest in plain words",
    "uninstall": "Take Callback off this computer; your own folder me/ stays unless you say otherwise",
    "init": "Create your me/ folder from the templates (never overwrites)",
    "setup": "The whole list of setup steps and the next one (the same as: next --all)",
    "doctor": "Check what works on this computer: Python, YAML, PDF maker, job boards, keys, password manager",
    "card": "What Callback can do on this computer, and the permission levels you gave",
    "status": "Every open item: what needs you, what is due, what is ready to send, setup left",
    "search": "Find openings from every channel in me/search.yaml (--broaden widens title families step by step)",
    "sources": "List the job sources for your countries and the places to check by hand",
    "employers": "Your employer list: build (find each one's job system), pull (read their openings), check",
    "packs": "List the profession packs, or show one",
    "score": "Score the last search and pick the roles worth applying to",
    "tailor": "Make a resume and cover letter for one role, checked against your record and ATS-tested",
    "proof": "Make a one-page proof of work from your record (cleared rows only)",
    "ats": "Check a resume file for applicant-tracking-system problems (--templates checks every template)",
    "answers": "Answer one screening question from your answer bank",
    "track": "List, add, update, verify, sync, export or import tracker rows",
    "dashboard": "Write me/dashboard.html (open it in a browser)",
    "digest": "Write today's digest to me/digest/",
    "daily": "Today's loop: search, score, packs, digest, dashboard (never submits)",
    "apply": "Fill application forms, start to finish: picked roles in, filled forms out; you press Submit",
    "fill": "Prepare applications: apply sheets, kits, or filled browser tabs; you press Submit",
    "inbox": "Read job email (read-only): confirmations, replies, login codes",
    "connect": "Connect email (read-only), alerts, or your other AI tools; secrets go to this computer's password store",
    "briefing": "Today's briefing: replies, new jobs, follow-ups with drafts, dates, what is broken",
    "mcp": "Callback's tools for AI tools, over the Model Context Protocol (your AI tool starts it by itself)",
    "notify": "Send today's digest to your own phone or email (--dry-run, --test, --status)",
    "schedule": "Run the daily loop on a timer; stop/start is the kill switch",
    "outreach": "Drafts to hiring managers: list, draft, edit, approve, send approved ones (spaced, capped)",
    "interview": "Interview prep pack for a tracked role",
    "replies": "Sort job email by what to do next, or draft a reply",
    "offer": "Compare offers from a YAML file, or draft a counter",
    "network": "Agencies, unions and events for your field, and the people you asked for referrals",
    "pace": "This week's target and progress",
    "measure": "Reply and interview rates by family, resume variant, route, source and lane",
}


def out(text: str = "") -> None:
    from .ui import plain_commands
    print(plain_commands(str(text)))


def need_me() -> bool:
    if not paths.me("progress.md").is_file() and not paths.me("record.md").is_file():
        out("No me/ folder yet, so there is nothing to read.")
        out("Fix: callback init   (then callback next says what to do; or type /onboard in your AI tool)")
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
    from .ui import cols_table
    return cols_table(rows, cols, width=90)


# ---------------------------------------------------------------- commands

def cmd_init(a) -> int:
    r = subprocess.run([sys.executable, str(paths.ROOT / "scripts" / "init_me.py")], cwd=paths.ROOT)
    if r.returncode == 0 and paths.me_dir() == paths.ROOT / "me":
        out("")
        cmd_setup(a)
    return r.returncode


def cmd_setup(a) -> int:
    return cmd_next(argparse.Namespace(json=False, all=True, guide=False, later=None, now=None, level=None, hook=False))


def cmd_next(a) -> int:
    from . import steps
    return steps.command(a, main, out)


def cmd_essentials(a) -> int:
    from . import essentials
    return essentials.command(a, out)


def cmd_repair(a) -> int:
    from . import repair
    return repair.command(a, out)


def cmd_uninstall(a) -> int:
    from . import uninstall
    return uninstall.command(a, out)


def cmd_card(a) -> int:
    from .ui import capability_card, detect_capabilities, permission_table
    prof = _profile() if paths.me_dir().is_dir() else None
    perms = dict((prof.answers.get("permissions") or {}) if prof else {})
    perms.setdefault("L1", "yes" if prof else None)
    guidance = a.level or (prof.guidance if prof else "some_help")
    out(capability_card(detect_capabilities(me=paths.me_dir()), perms, guidance))
    out("")
    out(permission_table(perms, guidance))
    return 0


KEY_ENVS = [("Adzuna (more boards)", ["ADZUNA_APP_ID", "ADZUNA_APP_KEY"]), ("Jooble (more boards)", ["JOOBLE_API_KEY"]),
            ("USAJOBS (US federal)", ["USAJOBS_API_KEY", "USAJOBS_EMAIL"])]


def cmd_doctor(a) -> int:
    import os
    from .build import find_chrome, pdf_engine
    from .sources import jobspy_boards
    from .fill import vault
    from . import notify
    try:
        import yaml  # noqa: F401
        y = "yes (PyYAML)"
    except ImportError:
        y = "built-in reader"
    eng = pdf_engine()
    rows = [
        ("Python", sys.version.split()[0], "ok" if sys.version_info >= (3, 9) else "needs 3.9 or newer"),
        ("me/ folder", str(paths.me_dir()), "ok" if paths.me_dir().is_dir() else "run: callback init"),
        ("YAML", y, "ok"),
        ("PDF maker", eng or "none", "ok" if eng else "callback repair, or install Google Chrome"),
        ("Chrome or Edge (tab fill)", find_chrome() or "not found", "ok" if find_chrome() else "callback repair, or install Google Chrome"),
        ("pdftotext (PDF read-back)", shutil.which("pdftotext") or "not found", "ok" if shutil.which("pdftotext") else "ok, Callback has its own reader" if _has("pypdf") else "callback repair"),
        ("Main job scraper (Indeed, LinkedIn...)", "yes" if jobspy_boards.available() else "NOT INSTALLED",
         "ok" if jobspy_boards.available() else "NEEDED: callback repair"),
    ]
    for label, envs in KEY_ENVS:
        have = all(os.environ.get(e) for e in envs)
        rows.append((label, "set" if have else "not set", "ok" if have else "optional free key: " + ", ".join(envs)))
    pm = vault.available()
    rows.append(("Password manager CLI", ", ".join(pm) or "none", "ok" if pm else "needed only for accounts (Block 9)"))
    st = notify.setup_status()
    ready = [c for c, v in st.items() if v == "ready"]
    rows.append(("Alert channels", ", ".join(ready) or "none set", "ok" if ready else "optional: see playbooks/11-notify.md"))
    rows += [
        ("Kill switch", "ON" if paths.is_killed() else "off", "python3 -m callback schedule start" if paths.is_killed() else "ok"),
        ("Computer", f"{platform.system()} {platform.release()}", "ok"),
    ]
    from .ui import table
    out(table(["Check", "Found", "Next"], rows))
    bad = [r for r in rows if not r[2].startswith("ok")]
    out(f"\n{len(rows) - len(bad)} of {len(rows)} ok." + (" Items marked optional can wait." if bad else ""))
    if not jobspy_boards.available():
        out("The main job scraper is missing, so a search would miss most jobs. Fix it now: callback repair")
    if paths.me_dir().is_dir():
        paths.me("doctor.json").write_text(json.dumps({"at": datetime.now().isoformat(timespec="seconds"),
                                                       "ok": [r[0] for r in rows if r[2] == "ok"]}, indent=1))
    return 0


def _has(module: str) -> bool:
    import importlib.util
    return importlib.util.find_spec(module) is not None


def _profile():
    from .profile import load
    return load()


def _guided(prof) -> bool:
    return prof.guidance == "step_by_step"


def _open_items(prof, rows: list[dict], setup: list | None = None) -> list[dict]:
    """Every open item for status and the dashboard."""
    if setup is None:
        from . import steps
        setup = steps.open_items(steps.look())
    from .notify import due_follow_ups
    from .tools import NetworkTracker
    from . import outreach, ui
    try:
        follow = int(str((prof.answers.get("preferences") or {}).get("follow_up_days") or 7).strip())
    except ValueError:
        follow = 7
    try:
        net_due = NetworkTracker().due()
    except Exception:  # noqa: BLE001
        net_due = []
    try:
        drafts = outreach.load()
    except Exception:  # noqa: BLE001
        drafts = []
    return ui.open_items(rows, prof.answers, setup, drafts, net_due, due_follow_ups(rows, days=follow), paths.is_killed())


def cmd_status(a) -> int:
    if not need_me():
        return 1
    from .tracker import open_tracker
    from .tools import status_counts
    from . import ui
    prof = _profile()
    rows = open_tracker(prof.answers.get("tracker")).rows()
    from . import steps
    look = steps.look()
    items = _open_items(prof, rows, steps.open_items(look))
    at = look["stage"]
    where = "done" if not at else f"at step {steps.number(at)} of {len(steps.STAGES)}, {at.title}"
    header = (f"Callback {__version__} · setup: {where} · kill switch: {'ON' if paths.is_killed() else 'off'}"
              f" · {len(rows)} role{'' if len(rows) == 1 else 's'} tracked")
    tr = open_tracker(prof.answers.get("tracker"))
    text = ui.status_report(items, dict(status_counts(rows)), header, a.level or prof.guidance)
    try:
        from .tools import measure_line
        line = measure_line(rows, tr.events(), **_measure_settings(prof))
    except Exception:  # noqa: BLE001  (status never fails on the measure line)
        line = ""
    from .sources import grow, health
    from . import area
    more = "\n".join(x for x in (area.line(rows), health.lines(paths.me_dir()), grow.lines(paths.me_dir())) if x)
    out(text + (f"\n\n{line}" if line else "") + (f"\n\n{more}" if more else ""))
    return 0


def _countries(prof) -> list[str]:
    from .sources.catalog import norm_cc
    return [norm_cc(c) for c in ((prof.answers.get("places") or {}).get("countries") or []) if c]


def _regions(prof) -> list[str]:
    """Province or state codes: as given, or read from the places the person named ("Hamilton, ON", "Ontario")."""
    pl = prof.answers.get("places") or {}
    given = [str(r) for r in (pl.get("states_or_provinces") or pl.get("regions") or []) if r]
    if given:
        return given
    from .sources.base import US_STATES
    from .sources.boards import province_of
    texts = [str(c) for c in (pl.get("regions_cities") or []) if c] if isinstance(pl.get("regions_cities"), list) \
        else [str(pl.get("regions_cities") or "")]
    texts += [str((p or {}).get("center") or (p or {}).get("label") or "") for p in (prof.search or {}).get("places") or []
              if isinstance(p, dict)]
    out: list[str] = []
    for t in texts:
        for part in [t] + re.split(r"[:;]", t):
            code = province_of(part.strip())
            if not code:
                m = re.search(r",\s*([A-Z]{2})\s*$", part.strip())
                code = m.group(1) if m and m.group(1) in US_STATES else None
            if code and code not in out:
                out.append(code)
    return out


def load_country_pack(cc: str) -> dict:
    from .profile import load_pack
    return load_pack({"GB": "uk"}.get(cc.upper(), cc.lower()), "countries")


def search_config(prof) -> dict:
    """me/search.yaml, with gaps filled from answers.yaml: title families from the person's own words plus their
    profession pack, places from places, channels from the country catalog, and me/employers.csv when present."""
    from .sources import catalog, families as F
    cfg = dict(prof.search or {})
    if not cfg.get("families"):
        tw = (prof.answers.get("goal") or {}).get("target_work") or []
        cfg["families"] = F.families_from_words(tw, prof.pack())
    if not any((p or {}).get("label") or (p or {}).get("center") for p in cfg.get("places") or []):
        pl = prof.answers.get("places") or {}
        countries = pl.get("countries") or []
        cities = pl.get("regions_cities") or []
        cfg["places"] = [{"label": c, "center": c, "country": (countries or [""])[0], "modes": pl.get("modes") or []} for c in cities]
        if not cfg.get("remote") and "remote" in [str(m).lower() for m in pl.get("modes") or []]:
            cfg["remote"] = {"allowed": True, "countries": countries}
    ch = cfg.get("channels") or {}
    if not any(ch.get(k) for k in ("general_boards", "government_banks", "remote_boards", "employer_sites")):
        ccs = _countries(prof)
        modes = [str(m).lower() for m in ((prof.answers.get("places") or {}).get("modes") or [])]
        auto = catalog.channels_for(ccs, modes, regions=_regions(prof), fields=catalog.fields_for_packs(prof.pack_ids),
                                    country_packs={cc: load_country_pack(cc) for cc in ccs})
        merged = dict(ch)
        for k, v in auto.items():
            if not merged.get(k):
                merged[k] = v
        cfg["channels"] = merged
    cfg.setdefault("pack", prof.pack())
    cfg.setdefault("pack_ids", prof.pack_ids)
    cfg.setdefault("level", (prof.answers.get("goal") or {}).get("level"))
    emp = paths.me("employers.csv")
    if not cfg.get("employers_csv") and emp.is_file():
        cfg["employers_csv"] = str(emp)
    return cfg


def _report_table(report: dict) -> None:
    own = [v for v in report.values() if v.get("own_board")]
    main = {k: v for k, v in report.items() if v.get("status") != "by hand" and not v.get("own_board")}
    if own:  # dozens of employers: one line here, the detail is in sources.json
        read = [v for v in own if v.get("status") == "ok"]
        rest = len(own) - len(read)
        main["employers' own boards"] = {"status": "ok" if read else "error", "found": sum(v.get("found", 0) for v in own),
                                         "kept": sum(v.get("kept", 0) for v in own),
                                         "note": f"{len(read)} read, {len([v for v in read if v.get('kept')])} with matches" + (f", {rest} not read this time" if rest else "")}
    hand = {k: v for k, v in report.items() if v.get("status") == "by hand"}
    from .ui import table
    out(table(["Source", "Status", "Seen", "Matched your titles", "Note"],
              [[name, r.get("status"), r.get("found", 0), r.get("kept", 0), r.get("note", "")] for name, r in main.items()],
              width=70))
    if hand:
        out("\nCheck these yourself (no public feed):")
        for name, r in hand.items():
            out(f"- {name}: {r.get('note', '')}")


def cmd_search(a) -> int:
    if not need_me():
        return 1
    from . import http as H, dedupe
    from .sources import run_all, families as F, grow, health
    from .score import pick_lane
    prof = _profile()
    cfg = prof.search or {}
    if not (cfg.get("families") or (prof.answers.get("goal") or {}).get("target_work")):
        out("Your search has no job titles yet. Finish Block 2 and 3 of /onboard (or fill me/search.yaml families).")
        return 1
    cfg = search_config(prof)
    http = H.for_person(paths.me_dir(), max_requests=a.max_requests)
    say = (lambda m: print("  " + m, file=sys.stderr)) if not a.quiet else None
    only = a.only.split(",") if a.only else None

    lanes = (prof.scoring_policy().get("scoring") or {}).get("lanes") or []
    cfg["near"] = (lambda r: pick_lane(r, lanes) is not None) if lanes else None
    left: list[dict] = []
    grown: dict = {}

    def sources(c, seen):
        return run_all(c, http, pasted_dir=paths.me("pasted") if c.get("channels") else None, max_terms=a.terms, only=only,
                       progress=say, workers=a.workers, details_cap=a.details, seen=seen, left=left)

    def run(c):
        minutes = float(getattr(a, "minutes", 5) or 0)
        if only or minutes <= 0:
            return sources(c, [])
        got, rep, info = grow.run(c, http, paths.me_dir(), sources, minutes=minutes, progress=say, again=bool(grown))
        grown.update(info)
        return got, rep

    d = run_dir()
    info = None
    if a.broaden or a.tiers:
        tiers = tuple(t.strip() for t in a.tiers.split(",") if t.strip()) if a.tiers else (
            ("core",) if _guided(prof) else F.TIERS)
        rows, info = F.broaden(cfg, run, min_kept=a.min_kept, tiers=tiers)
        report = {k: v for rep in info["reports"].values() for k, v in rep.items()}
        paths.write_whole(d / "families.json", json.dumps(info["yields"], indent=1))
    else:
        cfg["families"] = [f for f in cfg.get("families") or [] if (f or {}).get("tier", "core") == "core"] or cfg.get("families") or []
        rows, report = run(cfg)
        F.attribute(rows, cfg.get("families") or [])
    from . import steps
    new = bool(rows)
    kept = steps.keep_finished(d, rows, report)  # no job site answered: the jobs found earlier today are not thrown away
    if kept:
        rows = dedupe.dedupe(rows + json.loads((d / "raw.json").read_text(encoding="utf-8")))
    else:
        rows = dedupe.dedupe(rows + ([] if only else grow.earlier_today(d / "raw.json", cfg)))
        paths.write_whole(d / "sources.json", json.dumps(report, indent=1))
    if new or not kept:
        paths.write_whole(d / "raw.json", json.dumps(rows, indent=1))
    health.record(paths.me_dir(), report)
    groups, text = health.left_out(left)
    paths.write_whole(d / "left-out.json", json.dumps(groups, indent=1))
    out(f"No job site answered this time. The {len(rows)} openings from today are kept in {d / 'raw.json'}.\n" if kept else
        f"Found {len(rows)} openings after removing duplicates. Saved to {d / 'raw.json'}.\n")
    _report_table(report)
    if grown:
        out(f"\nEmployer boards: {grown['known']} known, {grown['new']} found in this search, {grown['read']} read."
            + (f" {grown['later']} are left for the next run." if grown["later"] else ""))
    if text:
        out("\n" + text)
    bad = health.problems(paths.me_dir())
    if bad:
        out("\nSources to look at: " + "; ".join(f"{b['source']} ({b['state']})" for b in bad) + ".")
    if info:
        out("\n" + F.yield_table(info))
        if info.get("thin") and tuple(info.get("tiers_run") or ()) == ("core",):
            out("Few roles from your own titles. To widen to related titles: python3 -m callback search --tiers core,near,wide")
    if kept and not new:
        out("\nNothing new to sort. To see what is wrong: python3 -m callback repair")
        return 1
    out("\nNext: python3 -m callback score")
    return 0


def cmd_sources(a) -> int:
    import os
    from .sources import catalog, jobspy_boards
    prof = _profile() if paths.me_dir().is_dir() else None
    ccs = [catalog.norm_cc(c) for c in a.country.split(",")] if a.country else (_countries(prof) if prof else [])
    fields = catalog.fields_for_packs(prof.pack_ids) if prof else []
    src_rows = []
    for name, s in catalog.SOURCES.items():
        fits = "yes" if not ccs or any(catalog.source_fits(name, c) for c in ccs) else "no"
        if s.get("via") == "jobspy":
            ready = "yes" if jobspy_boards.available() else "pip install python-jobspy"
        elif s.get("key"):
            ready = "yes" if all(os.environ.get(k) for k in s["key"]) else "free key: " + ", ".join(s["key"])
        else:
            ready = "yes"
        src_rows.append([name, s["group"], fits, ready])
    from .ui import table
    out(table(["Source", "Group", "Fits your countries", "Ready"], src_rows))
    hand = catalog.by_hand(ccs or ["*"], fields, _regions(prof) if prof else [])
    if hand:
        out("\nCheck these yourself (no public feed):")
        for h in hand:
            out(f"- {h['name']}: {h['url']}")
    if "US" in ccs:
        out("\n" + catalog.NEOGOV_HINT)
    return 0


def cmd_employers(a) -> int:
    if not need_me():
        return 1
    from . import http as H, dedupe
    from .sources import universe
    if a.action == "signals":
        return _signals(a)
    csv_path = Path(a.csv) if a.csv else paths.me("employers.csv")
    if not csv_path.is_file():
        out(f"No employer list at {csv_path}. Copy templates/employers.csv there and add one employer per line "
            "(a name and a careers page is enough).")
        return 1
    rows = universe.load_csv(csv_path)
    http = H.for_person(paths.me_dir(), max_requests=a.max_requests)
    say = (lambda m: print("  " + m, file=sys.stderr))
    if a.action == "build":
        rows = universe.build(rows, http, do_probe=not a.no_probe, redetect=a.redetect, progress=say)
        universe.write_csv(rows, csv_path)
        out(md_table(rows, [("Employer", "company"), ("Job system", "ats"), ("Board", "slug"), ("Found by", "detected_from")]))
        out(f"\nSaved {csv_path}. Next: python3 -m callback employers pull")
        return 0
    if a.action == "check":
        rows = universe.validate(rows, http)
        universe.write_csv(rows, csv_path)
        stale = [r for r in rows if str(r.get("ats", "")).startswith("stale-")]
        out(f"Checked {len(rows)} employers; {len(stale)} boards no longer answer: " + (", ".join(r.get("company", "") for r in stale) or "none"))
        return 0
    if getattr(a, "browser", False):  # Dayforce portals read in Callback's own headless Chrome
        rows = [{**r, "_browser": True} for r in rows]
    got, report = universe.pull(rows, http)
    got = dedupe.dedupe(got)
    if a.details:  # read the full posting for roles whose titles fit, so scoring sees pay, shifts and requirements
        from .sources import enrich, families as F
        fams = search_config(_profile()).get("families") or []
        fits = [r for r in got if not fams or F.family_of(r.get("title", ""), fams)]
        try:
            enrich(fits, http, a.details)
        except Exception:  # noqa: BLE001  (caps or blocks: keep what was read)
            pass
    d = run_dir()
    raw = d / "raw.json"
    prev = json.loads(raw.read_text()) if raw.is_file() else []
    allrows = dedupe.dedupe(prev + got)
    paths.write_whole(raw, json.dumps(allrows, indent=1))
    out(f"Read {len(got)} openings from {len(rows)} employers; {len(allrows)} in today's results ({raw}).\n")
    _report_table(report)
    out("\nNext: python3 -m callback score")
    return 0


def _signals(a) -> int:
    """Employers likely to hire soon: funding and new-office news for your places, and fast growth in your results."""
    from . import http as H
    from .sources import signals
    prof = _profile()
    cfg = search_config(prof)
    cfg["countries"] = _countries(prof)
    http = H.for_person(paths.me_dir(), max_requests=a.max_requests)
    rows, report = signals.collect(cfg, http, paths.me("runs"), days=a.days)
    d = run_dir()
    paths.write_whole(d / "signals.json", json.dumps(rows, indent=1))
    out(f"{len(rows)} hiring signals (no posting yet). Saved to {d / 'signals.json'}.\n")
    if rows:
        out(md_table(rows, [("Employer", "company"), ("Signal", "title"), ("Date", "posted_at"), ("Link", "url")]))
    _report_table(report)
    out("\nThese are not postings. To reach out: python3 -m callback outreach (drafts only). "
        "To watch one for postings: add it to me/employers.csv.")
    return 0


def cmd_packs(a) -> int:
    from .profile import list_packs, load_pack
    if a.action == "show" and a.id:
        pk = load_pack(a.id)
        if not pk:
            out(f"No pack '{a.id}'. See them with: python3 -m callback packs")
            return 1
        fams = [f.get("name") for f in pk.get("title_families") or [] if isinstance(f, dict)]
        out(f"{pk.get('name') or a.id} ({a.id})")
        out(f"- Title families: {', '.join(str(f) for f in fams) or '-'}")
        out(f"- Licences: {', '.join(str(l.get('name') if isinstance(l, dict) else l) for l in pk.get('licences') or []) or '-'}")
        out(f"- Screening questions: {len(pk.get('screening_questions') or [])}")
        return 0
    rows = []
    for pid in list_packs():
        pk = load_pack(pid)
        rows.append({"id": pid, "name": pk.get("name") or pid, "covers": pk.get("covers") or ""})
    out(md_table(rows, [("Pack", "id"), ("Name", "name"), ("Covers", "covers")]))
    out("\nPut one id or a list in me/answers.yaml field.pack.")
    return 0


def _prior_picks(skip: Path | None = None) -> list[dict]:
    base = paths.me("runs")
    picks: list[dict] = []
    for f in sorted(base.glob("*/selected.json")) if base.is_dir() else []:
        if skip and f.parent == skip:
            continue
        try:
            picks += [p for p in json.loads(f.read_text()) if isinstance(p, dict)]
        except (ValueError, OSError):
            continue
    return picks


def cmd_score(a) -> int:
    if not need_me():
        return 1
    from .score import score_all
    from .select import select_jobs
    from .tracker import open_tracker
    prof = _profile()
    src = Path(a.file) if a.file else latest("raw.json")
    if not src or not src.is_file():
        out("No search results yet. Run: python3 -m callback search")
        return 1
    jobs = json.loads(src.read_text())
    pol = prof.scoring_policy()
    kept, dropped = score_all(jobs, pol)
    tr = open_tracker(prof.answers.get("tracker"))
    d = src.parent
    picked, rejected = select_jobs(kept, pol, tr.rows(), prior_picks=_prior_picks(skip=d), limit=a.limit)
    paths.write_whole(d / "scored.json", json.dumps(kept, indent=1))
    paths.write_whole(d / "dropped.json", json.dumps(dropped, indent=1))
    paths.write_whole(d / "rejected.json", json.dumps(rejected, indent=1))
    added = tr.add(picked) if not a.no_track else []
    ids = {r["dedupe_key"]: r["id"] for r in tr.rows()}
    for p in picked:
        p["id"] = ids.get(p.get("dedupe_key"), "")
    paths.write_whole(d / "selected.json", json.dumps(picked, indent=1))
    out(f"Scored {len(kept)}, dropped {len(dropped)} (deal breakers, blocklist, off-area or under your pay floor). "
        f"Picked {len(picked)}; {len(added)} new in the tracker; {len(rejected)} passed over (see rejected.json).\n")
    out(md_table(picked, [("#", "id"), ("Fit", "fit_score"), ("Tier", "tier"), ("Employer", "company"), ("Role", "title"),
                          ("Place", "location"), ("Pay", "pay"), ("Posted", "posted_at"), ("Link", "url"), ("Why", "fit_reasons")]))
    if a.show_dropped and (dropped or rejected):
        out("\nDropped:\n" + md_table(dropped[:30], [("Employer", "company"), ("Role", "title"), ("Why", "fit_reasons")]))
        out("\nPassed over:\n" + md_table(rejected[:30], [("Employer", "company"), ("Role", "title"), ("Why", "reject_reason")]))
    from . import area
    aside = area.line(tr.rows())
    if aside:
        out("\n" + aside)
    out("\nNext: python3 -m callback tailor <#>   (one role at a time)")
    return 0


def _find_job(rid: str) -> dict | None:
    from .tracker import open_tracker
    prof = _profile()
    row = open_tracker(prof.answers.get("tracker")).get(rid)
    if not row:
        return None
    job = {**row, "id": row["id"], "company": row["company"], "title": row["title"], "url": row["url"],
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


def _fetch_posting(job: dict) -> str:
    """One polite read of the posting page when the search kept no description. '' when it cannot."""
    from . import http as http_mod
    from .sources import DETAIL_FAMILIES, pages
    from .sources import ats as ats_mod
    try:
        h = http_mod.for_person(paths.me_dir())
        if job.get("ats") in DETAIL_FAMILIES and job.get("ats") != "site":
            return ats_mod.details(job, h) or ""
        return (pages.detail(job["url"], h) or {}).get("description") or ""
    except Exception:  # noqa: BLE001  (offline, blocked or an odd page: fall back to a pasted posting)
        return ""


def cmd_tailor(a) -> int:
    if not need_me():
        return 1
    from .build import tailor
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
    if a.cover_edited:
        from .build import rebuild_cover
        d = paths.me("packs", a.id)
        if not (d / "cover.md").is_file():
            out(f"No cover letter yet for #{a.id}. Run: python3 -m callback tailor {a.id}")
            return 1
        r = rebuild_cover(prof, job, d, make_pdf=not a.no_pdf)
        if r["errors"]:
            out("Not ready: these lines in cover.md are not backed by your record. Fix them, then run this again.")
            for e in r["errors"]:
                out(f"- {e}")
            return 1
        out(f"Cover letter remade from cover.md: {r['words']} words, claims check clean" + (", PDF made." if r["pdf"] else "."))
        return 0
    if not job["description"] and job.get("url"):
        job["description"] = _fetch_posting(job)
        if job["description"]:
            pf = paths.me("packs", a.id, "posting.txt")
            pf.parent.mkdir(parents=True, exist_ok=True)
            pf.write_text(job["description"], encoding="utf-8")
            out(f"Read the posting from {job['url']}")
    if not job["description"]:
        out("No posting text for this role. Paste it into a file and run: python3 -m callback tailor "
            f"{a.id} --posting <file>")
        return 1
    kw = list((prof.pack().get("keyword_weights") or {}).keys())
    res = tailor(prof, job, paths.me("packs", a.id), research_line=a.research or "", pack_keywords=kw,
                 make_pdf=not a.no_pdf, style=a.style, max_pages=a.pages)
    tr = open_tracker(prof.answers.get("tracker"))
    kws = res.get("keywords") if isinstance(res.get("keywords"), dict) else {}
    tr.update(a.id, status="ready" if res["ready"] else "packed", ats_score=res.get("ats_score") or "",
              resume_file=res["files"].get("resume", ""), cover_file=res["files"].get("cover", ""),
              keyword_coverage=kws.get("coverage", ""))
    d = res["dir"]
    out(f"Pack for #{a.id}: {job['title']} at {job['company']} -> {d}")
    out(f"- Template: {res.get('style')}, {res.get('pages') or '?'} page(s) of {res.get('max_pages')}. Headline: {res.get('headline')}")
    out(f"- Claims check: {'all lines trace to your record' if not res['claims_errors'] else str(res['claims_errors']) + ' problem(s), see claims.md'}")
    out(f"- ATS check: {'PASS' if res['ats_pass'] else 'FAIL'} (structure {res.get('ats_score')}/100), see ats.txt")
    out(f"- PDF: {'made' if res['pdf'] else 'not made: ' + res['pdf_note']}")
    out(f"- Cover letter: {res['cover_words']} words (cover.md; cover.txt for paste-in boxes)")
    if kws.get("surface"):
        out(f"- In your record, can be added: {', '.join(kws['surface'][:12])}")
    if kws.get("never_add"):
        out(f"- Not in your record, never added: {', '.join(kws['never_add'][:12])}")
    for w in (res.get("cover_warnings") or []) + (res.get("headline_warnings") or []):
        out(f"- Note: {w}")
    out("Ready to send." if res["ready"] else "Not ready: fix what claims.md or ats.txt shows, then run tailor again.")
    return 0 if res["ready"] else 2


def cmd_proof(a) -> int:
    if not need_me():
        return 1
    from .build import proof_page
    prof = _profile()
    res = proof_page(prof, paths.me("proof"), make_pdf=not a.no_pdf)
    out(f"Proof of work: {res.get('html')}")
    out(f"- PDF: {'made' if res.get('pdf') else 'not made: ' + str(res.get('pdf_note') or 'skipped')}")
    if res.get("score") is not None:
        out(f"- ATS structure: {res.get('score')}/100")
    if res.get("note"):
        out(f"- {res['note']}")
    return 0


def cmd_ats(a) -> int:
    from .ats import main
    argv = list(a.rest or [])
    if "--guidance" not in argv and paths.me_dir().is_dir():
        try:
            argv += ["--guidance", _profile().guidance]
        except Exception:  # noqa: BLE001
            pass
    return main(argv)


def cmd_answers(a) -> int:
    from .answers import answer
    prof = _profile()
    ctx = {k: v for k, v in {"country": a.country, "lane": a.lane, "company": a.company, "pay": a.pay,
                              "referrer": a.referrer, "region": a.region}.items() if v}
    r = answer(a.question, prof.answers, ctx, a.kind, a.options.split("|") if a.options else None, pack=prof.pack())
    out(json.dumps(r, indent=1, default=str))
    return 0


def cmd_track(a) -> int:
    if not need_me():
        return 1
    from . import tracker as T
    prof = _profile()
    kind = prof.answers.get("tracker")
    tr = T.open_tracker(kind)
    if getattr(tr, "note", ""):
        out(tr.note)
    if a.action == "list":
        rows = tr.rows()
        from . import area
        aside = area.line(rows)
        want = T.normalize_status(a.status) if a.status else ""
        rows = [r for r in rows if r.get("status") == want] if want else [r for r in rows if r.get("status") != T.OUTSIDE]
        cols = [("#", "id"), ("Employer", "company"), ("Role", "title"), ("Fit", "fit_score"), ("Status", "status"), ("Proof", "evidence_ref")]
        if want == T.OUTSIDE:
            why = {e["application_id"]: e["detail"] for e in tr.events() if e["kind"] == "area"}
            rows = [{**r, "why": why.get(r["id"], "")} for r in rows]
            cols = cols[:4] + [("Place", "location"), ("Why", "why")]
        out(md_table(rows, cols) if rows else "No rows yet." if not aside else "No open rows.")
        if aside:
            out("\n" + aside)
        return 0
    if a.action == "add":
        if not (a.company and a.title):
            out("Give at least --company and --title.")
            return 1
        was = {r["id"]: r["status"] for r in tr.rows()}
        added = tr.add([{"company": a.company, "title": a.title, "url": a.url or "", "source": a.source or "manual"}])
        if not added:
            from .dedupe import key as dkey
            old = tr.find(dkey(a.company, a.title)) or {}
            if was.get(old.get("id")) == T.OUTSIDE:
                tr.update(old["id"], status="found")  # their own word counts more than the area
                out(f"Already tracked as #{old['id']}. It was set aside; it is open again.")
                return 0
        out(f"Added #{added[0]['id']}." if added else "Already tracked.")
        return 0
    if a.action == "sync":
        out(T.sync(tr, kind, prof.answers.get("tracker_settings") or {}))
        return 0
    if a.action == "export":
        dest = Path(a.id) if a.id else paths.me("tracker.json")
        T.export_json(tr.rows(), tr.events(), dest)
        out(f"Wrote {dest}.")
        return 0
    if a.action == "import":
        if not a.id:
            out("Which file? python3 -m callback track import <file.json>")
            return 1
        rows, _ = T.import_json(Path(a.id))
        st = tr.import_rows(rows)
        out(f"Imported: {st.get('inserted', 0)} added, {st.get('updated', 0)} updated. Rows marked verified without proof "
            "came in as submitted, not verified.")
        return 0
    if not a.id:
        out(f"Which row? python3 -m callback track {a.action} <#>")
        return 1
    try:
        if a.action == "verify":
            if not a.proof:
                out("Give the proof: --proof \"email 2026-12-15: Application received\"")
                return 1
            r = tr.mark_verified(a.id, a.proof, a.kind or "email")
        else:
            changes = dict(kv.split("=", 1) for kv in a.set or [])
            if a.status:
                changes.setdefault("status", a.status)
            if T.normalize_status(changes.get("status", "")) == "submitted":
                row = tr.get(a.id) or {}
                recent = [r for r in T.company_recent(tr.rows(), row.get("company", "")) if r.get("id") != a.id]
                if len(recent) >= 2:
                    out(f"Note: {len(recent)} other applications to {row.get('company')} in the last 30 days (the rule is 2 at most).")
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
    tr = open_tracker(prof.answers.get("tracker"))
    rows = tr.rows()
    p = dashboard.write(rows, dashboard.latest_matches(rows), prof.name, todo=_open_items(prof, rows), events=tr.events(),
                        **dashboard.settings_from(prof.answers, prof.policy))
    out(f"Dashboard: {p}")
    if a.open:
        import webbrowser
        webbrowser.open(Path(p).resolve().as_uri())
    return 0


def cmd_digest(a) -> int:
    if not need_me():
        return 1
    from . import notify, dashboard
    from .tracker import open_tracker
    prof = _profile()
    fd = int((prof.answers.get("preferences") or {}).get("follow_up_days") or 7)
    rows = open_tracker(prof.answers.get("tracker")).rows()
    text = notify.digest(rows, dashboard.latest_matches(rows),
                         follow_days=fd, guidance=prof.guidance, blanks=prof.answers.get("needs_you") or [])
    p = notify.write_digest(text)
    out(text if a.print else f"Digest: {p}")
    return 0


def cmd_daily(a) -> int:
    if paths.is_killed():
        out("Stopped: the kill switch is on. python3 -m callback schedule start turns it back on.")
        return 0
    if not need_me():
        return 1
    if a.scheduled:
        from . import morning
        code = morning.run("evening" if a.evening else "morning", _profile(), a.packs if a.packs is not None else 3,
                           ["--terms", str(a.terms), "--max-requests", str(a.max_requests), "--minutes", str(a.minutes)], say=out)
        if not a.evening:
            for page in (lambda: cmd_digest(argparse.Namespace(print=False)), lambda: cmd_dashboard(argparse.Namespace(open=False))):
                try:
                    page()
                except Exception as e:  # noqa: BLE001
                    out(f"digest: {type(e).__name__}")
        return code
    failed = False
    steps = [("search", cmd_search), ("score", cmd_score)]
    ns = argparse.Namespace(max_requests=a.max_requests, terms=a.terms, only=None, quiet=False, file=None,
                            no_track=False, show_dropped=False, broaden=False, tiers=None, min_kept=15, workers=8, minutes=a.minutes,
                            details=10, limit=None)
    for name, fn in steps:
        out(f"\n## {name}\n")
        if fn(ns) != 0:
            out(f"Stopped at {name}.")
            failed = True
            break
    if a.packs:
        sel = latest("selected.json")
        for j in (json.loads(sel.read_text()) if sel else [])[: a.packs]:
            if j.get("id"):
                out(f"\n## tailor #{j['id']}\n")
                cmd_tailor(argparse.Namespace(id=j["id"], posting=None, research=None, no_pdf=False, style=None, pages=None, cover_edited=False))
    cmd_digest(argparse.Namespace(print=False))
    cmd_dashboard(argparse.Namespace(open=False))
    return 1 if failed else 0


def cmd_apply(a) -> int:
    from .schedule import is_scheduled
    if is_scheduled():
        out("Refused: filling forms never runs on a timer. Run /fill yourself.")
        return 1
    if not need_me():
        return 1
    from .fill.apply import main as apply_main
    return apply_main(a, out=out)


def cmd_fill(a) -> int:
    from .schedule import is_scheduled
    if is_scheduled():
        out("Refused: filling forms never runs on a timer. Run /fill yourself.")
        return 1
    if not need_me():
        return 1
    from .fill.cli import main as fill_main
    return fill_main(a, out=out)


def cmd_inbox(a) -> int:
    if not need_me():
        return 1
    from . import inbox, morning, notify
    from .tracker import open_tracker
    prof = _profile()
    prefs = prof.answers.get("preferences") or {}
    source = a.source or prefs.get("inbox_source") or "files"
    if a.add:
        try:
            n = len(inbox.from_json(Path(a.add)))
        except (OSError, ValueError):
            out(f"{a.add} is not a JSON list of emails. Each needs from, subject, date and body.")
            return 1
        to = paths.me("inbox", f"chat-{datetime.now():%Y%m%d-%H%M%S}.json")
        to.parent.mkdir(parents=True, exist_ok=True)
        to.write_text(Path(a.add).read_text(encoding="utf-8"), encoding="utf-8")
        out(f"Took over {n} emails from the chat.")
        source = "files"
    follow = a.follow_days or morning._follow_days(prof)
    days = a.days or (inbox.days_to_read() if a.sweep else 14)
    where = Path(a.dir) if a.dir else None
    try:
        if a.action == "codes":
            msgs = inbox.fetch(source, min(days, 2), a.folder, a.query or "", where)
            codes = inbox.recent_codes(msgs, a.minutes, a.sender or "")
            out(md_table(codes, [("Code", "code"), ("From", "from"), ("Subject", "subject"), ("Date", "date")]) if codes
                else f"No login codes in the last {a.minutes} minutes.")
            return 0
        msgs, res = inbox.sweep(open_tracker(prof.answers.get("tracker")), source, days, follow, a.folder, a.query or "", where)
    except RuntimeError as e:
        if a.action == "codes":
            inbox.note_read(source, 0, str(e))
        out(str(e))
        return 1
    fresh = [r for r in res if r["new"]]
    if a.sweep:
        need = [r for r in fresh if r.get("id") and r["kind"] in notify.POSITIVE and not r["caution"]]
        paths.write_whole(run_dir() / "sweep.json", json.dumps({"need_you": len(need)}))
        out(f"Read {len(msgs)} messages: {len(fresh)} new about your job search, {len(need)} need you.")
        return 0  # the morning run sends one alert for everything
    if not res:
        out("No job email found.")
        return 0
    out(md_table(res, [("Kind", "kind"), ("Employer", "company"), ("Subject", "subject"), ("Date", "date"),
                       ("Match", "match"), ("Do next", "action"), ("Code", "code")]))
    ch = notify.channels_from(prof.answers)
    if ch:
        notify.alert_replies(res, ch, quiet=prefs.get("quiet_hours"))
    return 0


def cmd_connect(a) -> int:
    from . import aitools, connect, keystore, notify, oauth
    if not need_me():
        return 1
    what = a.what or "status"
    known = [t for t in aitools.places()]
    try:
        if a.remove:
            if what == "ai":
                for t in [a.name] if a.name in known else [k for k in known if aitools.has(k)]:
                    out(aitools.change(t, remove=True))
                return 0
            done = connect.remove(what if what in ("email", "alerts") else "all")
            out("\n".join(done) or "Nothing was connected.")
            if what not in ("email", "alerts"):
                for t in [k for k in known if aitools.has(k) and aitools.points_here(k)]:
                    out(aitools.change(t, remove=True))
            return 0
        if what == "check":
            out(connect.finish(a.wait))
            if str(connect.load().get("email", {}).get("route")) == "microsoft" and not paths.me("runs", "inbox-last.json").exists():
                return _first_read()
            return 0
        if what == "ai":
            return _connect_ai(a, aitools, known)
        if what == "alerts":
            if not a.name:
                out(md_table([{"c": k, "h": v} for k, v in connect.ALERT_HOW.items()], [("Channel", "c"), ("What it takes", "h")]))
                out("Then: callback connect alerts <channel>")
                return 0
            out(connect.alerts(a.name, a.here))
            return 0
        if what == "status":
            st = connect.state()
            if a.json:
                out(json.dumps({**st, "ai_tools": aitools.found()}, indent=1))
                return 0
            e = st["email"]
            out(f"Email: {e['address'] + ', by ' + e['route'] if e['connected'] else 'not connected. Next: callback connect email <address>'}"
                + ("" if not e["connected"] or e["works_on_timer"] else " (only while you are in the chat, not on the timer)") + (f". Last problem: {e['problem']}" if e["problem"] else ""))
            out(f"Alerts: {st['alerts'] or 'this computer (the default). Others: callback connect alerts'}")
            out(f"Password store: {st['password_store']}")
            out("AI tools: " + "; ".join(f"{t['title']} {'has Callback' if t['added'] else 'does not have Callback yet'}" for t in aitools.found() if t["here"]))
            return 0
        address = a.name if what == "email" else what
        if not address:
            out("Which address do you use for applications? Then: callback connect email <address>")
            return 1
        if not connect.valid(address):
            out(f"{address} is not an email address.")
            return 1
        if str((_profile().answers.get("permissions") or {}).get("L3") or "").lower() in ("no", "false"):
            out("You said no to reading email (L3 in me/answers.yaml). If you changed your mind, set it to yes first.")
            return 1
        p = connect.provider(address)
        ways = connect.routes(address, p)
        if not a.route:
            if a.json:
                out(json.dumps({"address": address, "provider": p["title"], "routes": ways, "password_store": keystore.works()[1], "checked": connect.CHECKED}, indent=1))
                return 0
            for n, w in enumerate(ways, 1):
                out(f"{'Best' if n == 1 else 'Or'}: {w['route']}, about {w['minutes']} minutes, {'also works on the timer' if w['timer'] else 'only while you are in the chat'}. {w['why']}")
                for i, s in enumerate(w["steps"], 1):
                    out(f"  {i}. {s}")
                for s in w.get("notes") or []:
                    out(f"  Note: {s}")
                out(f"  Then: {w['command']}" + (f"\n  The provider's own page: {w['help']}" if w.get("help") else ""))
            ok, store = keystore.works()
            out(f"Secrets go into a window of your computer and from there to the {store}. Never paste them in the chat." if ok else f"Not possible yet: {store}.")
            return 0
        page = next((w.get("page") for w in ways if w["route"] == a.route), "")
        if a.open and page:
            connect.open_page(page)
        if a.route == "app-password":
            out(connect.email_app_password(address, a.host or "", a.port or 0, a.here, p=p))
        elif a.route == "google":
            out(connect.email_google(address, a.client_id or "", a.here))
        elif a.route == "microsoft":
            out(connect.email_microsoft(address, a.client_id or "", a.tenant))
            return 0
        else:
            out(connect.email_chat(address))
            return 0
        return _first_read()
    except hidden.NoScreen as e:
        out(f"The secret could not be asked for: {e}. The person can do it in their own terminal window, where nothing shows while they type:\n"
            f"  {paths.ROOT / 'scripts' / 'cb'} {' '.join(shlex.quote(x) for x in sys.argv[1:] if x != '--open')} --here")
        return 1
    except (connect.ConnectError, oauth.SignInError, keystore.StoreError, aitools.ToolFileError, RuntimeError) as e:
        out(str(e))
        return 1


def _first_read() -> int:
    """Right after connecting: read two weeks of mail, so that the person sees at once that it works."""
    from . import schedule
    code = main(["inbox", "--sweep", "--days", "30"])
    out("See the results with: callback inbox")
    try:
        h = schedule.health()
        if h["mine"] and h["at"] and "evening" not in " ".join(schedule.status()["installed"]):
            out(f"Your timer reads email every morning from now on. For an evening look too: callback schedule install --yes --hour {h['at'][0]} --minute {h['at'][1]} --evening 18:00")
        elif not h["mine"]:
            out("To have this done every day by itself: callback schedule install --yes")
    except Exception:  # noqa: BLE001
        pass
    return code


def _connect_ai(a, aitools, known) -> int:
    if a.name and a.name not in known:
        out("Claude Code needs nothing: open this folder in it, and say yes when it asks about the callback server." if a.name.startswith("claude-code")
            else f"Choose one: {', '.join(known)}")
        return 0 if a.name.startswith("claude-code") else 1
    if not a.name:
        out(md_table([{**t, "s": "has Callback" if t["added"] else "can be added" if t["here"] else "not on this computer"} for t in aitools.found()],
                     [("Tool", "title"), ("State", "s"), ("Settings file", "file")]))
        out(f"To add it: callback connect ai <{'|'.join(known)}>")
        return 0
    if not a.yes:
        aitools.new_text(a.name, aitools._read(aitools.places()[a.name]["file"]))  # raises now when the file cannot be changed safely
        out(aitools.shown(a.name))
        out(f"Nothing was changed yet. After the person's yes: callback connect ai {a.name} --yes")
        return 0
    out(aitools.change(a.name))
    return 0


def cmd_mcp(a) -> int:
    from .mcp import serve
    return serve()


def cmd_briefing(a) -> int:
    if not need_me():
        return 1
    from . import morning

    def tailor(rid: str) -> int:
        return cmd_tailor(argparse.Namespace(id=rid, posting=None, research=None, no_pdf=False, style=None, pages=None, cover_edited=False))
    return morning.cmd_briefing(a, _profile(), out, tailor)


def cmd_notify(a) -> int:
    from . import notify
    if a.status:
        st = notify.setup_status()
        from .ui import table
        out(table(["Channel", "Setup"], list(st.items())))
        return 0
    prof = _profile()
    ch = a.channel or notify.channels_from(prof.answers)
    if a.test:
        out(json.dumps(notify.send_test(ch)))
        return 0
    p = latest_digest()
    if not p:
        out("No digest yet. Run: python3 -m callback digest")
        return 1
    quiet = (prof.answers.get("preferences") or {}).get("quiet_hours")
    from .ui import table
    if a.dry_run:
        out(f"Dry run: nothing sent. Digest: {p}")
        out(table(["Channel", "Set up", "Would send"], notify.dry_run(p.read_text(), ch, quiet)))
        return 0
    res = notify.send("Callback digest", p.read_text(), ch, quiet=quiet)
    word = {True: "sent", False: "not set up (see playbooks/11-notify.md)"}
    out(table(["Channel", "Result"], [[k, word.get(v, v) if isinstance(v, bool) else v] for k, v in res.items()]))
    return 0


def latest_digest() -> Path | None:
    d = paths.me("digest")
    f = sorted(d.glob("*.md")) if d.is_dir() else []
    return f[-1] if f else None


def _hm(s: str | None) -> tuple[int, int] | None:
    if not s:
        return None
    h, _, m = s.partition(":")
    return int(h), int(m or 0)


def cmd_schedule(a) -> int:
    from . import schedule
    evening, outreach_at = _hm(None if a.evening in ("off", "none") else a.evening), _hm(a.outreach)
    if a.action in ("plan", "install") and not a.evening:  # keep the evening look they chose; with a connected mailbox it is on
        from . import connect
        evening = _hm(connect.load().get("evening") or ("18:00" if connect.state()["email"]["works_on_timer"] else None))
    if a.action == "plan":
        p = schedule.plan(a.hour, a.minute, evening, outreach_at, kind=a.kind)
        guidance = _profile().guidance if paths.me_dir().is_dir() else "some_help"
        out(schedule.explain(p, guidance))
        out("")
        out(f"{p['os']}: {p['kind']}" + (f" at {p['path']}" if p.get("path") else ""))
        out(p["content"])
        return 0
    if a.action == "install" and a.dry_run:
        p = schedule.plan(a.hour, a.minute, evening, outreach_at, kind=a.kind)
        out("Dry run: nothing written, nothing installed. These would be written:")
        for f in p["files"]:
            out(f"- {f['path']}")
        for c in p.get("commands") or []:
            out("- would run: " + " ".join(str(x) for x in c))
        if p["kind"] == "launchd":
            out("- would run: launchctl load <each file above>")
        out("To install for real: python3 -m callback schedule install --yes (needs L5)")
        return 0
    if a.action == "install":
        l5 = (_profile().answers.get("permissions") or {}).get("L5")
        if l5 is False or str(l5 or "").strip().lower() == "no":
            out("You said no to timers (level L5 in me/answers.yaml). If you changed your mind, set it to yes first. "
                "To see what it would do: callback schedule install --dry-run")
            return 1
        if not a.yes:
            out("This installs a daily timer on this computer. To see it first: callback schedule install --dry-run. "
                "To install, once the person said yes: callback schedule install --yes")
            return 1
        where = schedule.protected_folder()
        if where:
            out(f"Note: this folder is in {where}. A Mac may stop programs that run by themselves from opening it. "
                "If the test run fails, move the folder into your home folder.")
        kind = a.kind or schedule.detect_kind()
        proven = schedule.health(kind)
        proven = proven["state"] == "ok" and proven["mine"]
        if not proven:
            schedule.want_proof(kind)
        said = schedule.install(a.hour, a.minute, evening, outreach_at, kind=a.kind)
        out(said)
        if not said.startswith("Installed"):
            schedule.request_path().unlink(missing_ok=True)
            return 1
        if not l5:  # the yes given for this command is the yes to the daily search
            from . import yamledit
            yamledit.update(paths.me("answers.yaml"), {("permissions", "L5"): "yes"})
        from . import connect
        if a.evening:
            connect.save("evening", None if a.evening in ("off", "none") else a.evening)
        if proven:
            out("The timer was already proven, so there is no new test run.")
            return 0
        bad = schedule.ask_for_proof(kind)
        out(f"The test run could not be started: {bad}" if bad else
            "Now your computer does one run by itself, to prove that it works. It takes a few minutes. Check it with: callback next")
        return 1 if bad else 0
    if a.action == "status":
        s = schedule.status(a.kind)
        h = schedule.health(a.kind)
        out(f"{s['kind']}: installed {', '.join(s['installed']) or 'nothing'}; kill switch {'ON' if s['kill_switch'] else 'off'}; log {s['log']}")
        out(f"Daily search: {h['state']}" + (f", {h['detail']}" if h["detail"] else ""))
        for line in s["last"]:
            out(line)
        return 0
    if a.action == "remove":
        out(schedule.remove(a.kind))
        return 0
    out(schedule.stop() if a.action == "stop" else schedule.start())
    return 0


def _file_or_text(s: str) -> str:
    """A path or the words themselves. A long message is not a file name (the system answers with an error, not with no)."""
    try:
        return Path(s).read_text(encoding="utf-8") if s and "\n" not in s and Path(s).is_file() else s
    except OSError:
        return s


def cmd_outreach(a) -> int:
    from . import outreach
    prof = _profile()
    if a.action == "list":
        items = outreach.load()
        out(md_table(items, [("#", "id"), ("To", "to"), ("Channel", "channel"), ("Kind", "kind"), ("Subject", "subject"),
                             ("Status", "status")]) if items else "No drafts yet.")
    elif a.action == "draft":
        if not a.to:
            out("Who to? --to <address>")
            return 1
        body = _file_or_text(a.body or "")
        it = outreach.add_draft(a.to, a.subject, body, a.channel, a.job or "", kind=a.kind)
        out(f"Draft #{it['id']} saved. It sends only after: python3 -m callback outreach approve {it['id']}")
    elif a.action == "edit":
        if not a.ids:
            out("Which draft? python3 -m callback outreach edit <#> --body <file or text>")
            return 1
        ch = {}
        if a.body is not None:
            ch["body"] = _file_or_text(a.body)
        if a.subject:
            ch["subject"] = a.subject
        it = outreach.edit(a.ids[0], **ch)
        out(f"#{it['id']} is now {it['status']}." + (" Approve it again to send." if it["status"] == "draft" else ""))
    elif a.action == "drop":
        out(f"Dropped: {', '.join(i['id'] for i in outreach.drop(a.ids)) or 'none'}")
    elif a.action == "summary":
        s = outreach.summary()
        out(", ".join(f"{v} {k}" for k, v in s.items()) or "No drafts yet.")
    elif a.action == "approve":
        ok = [i["id"] for i in outreach.approve(a.ids)]
        out(f"Approved: {', '.join(ok) or 'none (only drafts without open [slots] can be approved)'}")
        if ok and not outreach.can_send():
            out("Nothing is sent yet. Next: callback outreach open")
    elif a.action == "sent":
        from .tracker import open_tracker
        hit = outreach.sent_by_person(a.ids)
        tr = open_tracker(prof.answers.get("tracker"))
        rows = {str(r["id"]): r for r in tr.rows()}
        for i in hit:
            r = rows.get(str(i.get("job_id")))
            if r and i.get("kind") == "follow_up":
                tr.update(r["id"], follow_up_at=(datetime.now() + timedelta(days=7)).strftime("%Y-%m-%d"))
            elif r and str(r.get("needs_you") or "").startswith(("reply to", "employer asked")):
                tr.update(r["id"], needs_you="")
        out(f"Written down as sent by the person: {', '.join(i['id'] for i in hit)}." if hit else "Which one? Only an approved draft can be marked: callback outreach sent <#>")
    elif a.action == "open" or a.go and not outreach.can_send() and not os.environ.get("CALLBACK_SCHEDULED"):
        from . import connect
        own = (connect.load().get("email") or {}).get("address") or (prof.answers.get("identity") or {}).get("email") or ""
        out(outreach.open_in_mail(a.ids, str(own), policy=prof.policy))
    else:
        for line in outreach.run(prof.policy, prof.answers, dry_run=not a.go):
            out(line)
    return 0


def cmd_interview(a) -> int:
    from .tools import interview_pack
    prof = _profile()
    job = _find_job(a.id)
    if not job:
        out(f"No tracker row #{a.id}.")
        return 1
    text = interview_pack(prof, job, prof.pack(), fmt=a.format or "")
    p = paths.me("packs", a.id, "interview.md")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    out(text)
    return 0


def cmd_replies(a) -> int:
    if a.action == "draft":
        from .tools import reply_scaffold
        from .tracker import open_tracker
        prof = _profile()
        row = open_tracker(prof.answers.get("tracker")).get(a.id or "") if a.id else {}
        if a.id and not row:
            out(f"No tracker row #{a.id}.")
            return 1
        out(reply_scaffold(a.kind, row or {}, prof.answers))
        return 0
    from . import inbox
    msgs = inbox.from_eml_dir(Path(a.dir) if a.dir else paths.me("inbox"))
    rows = inbox.sort_replies(msgs)
    out(md_table(rows, [("Kind", "kind"), ("From", "from"), ("Subject", "subject"), ("Do next", "action")]) if rows else "No replies found.")
    return 0


def cmd_offer(a) -> int:
    from . import yamlite
    from .tools import offer_compare, counter_scaffold, _num
    data = yamlite.load_file(Path(a.file))
    offers = data.get("offers") or []
    answers = _profile().answers if paths.me_dir().is_dir() else {}
    floor = _num((answers.get("pay") or {}).get("floor")) or None
    hours = float(data.get("hours_per_week") or 40)
    for o in offers:
        o.setdefault("hours_per_week", hours)
    table, _ = offer_compare(offers, hours, floor=floor)
    out(table)
    if a.counter:
        mine = next((o for o in offers if str(o.get("name", "")).lower() == a.counter.lower()), None)
        if not mine:
            out(f"\nNo offer named {a.counter} in {a.file}.")
            return 1
        out("\n" + counter_scaffold(mine, answers, [o for o in offers if o is not mine], a.ask))
    return 0


def cmd_network(a) -> int:
    from .tools import NetworkTracker, network_list, referral_ask_scaffold
    prof = _profile()
    nt = NetworkTracker()
    try:
        if a.action == "add":
            if not a.name:
                out("Who? python3 -m callback network add \"<name>\" --ask referral")
                return 1
            r = nt.add(a.name, a.ask, a.company or "", a.relationship or "", a.role_id or "")
            out(f"Added #{r['id']} {r['name']} ({r['ask_kind']}).")
        elif a.action == "update":
            r = nt.update(a.name, status=a.status) if a.status else None
            out(f"#{r['id']} {r['name']}: {r['status']}" if r else "Give --status.")
        elif a.action == "due":
            due = nt.due()
            out(md_table(due, [("#", "id"), ("Name", "name"), ("Company", "company"), ("Asked", "asked_at")]) if due
                else "Nobody to nudge today.")
        elif a.action == "draft":
            person = next((r for r in nt.rows() if r["id"] == str(a.name)), None)
            if not person:
                out(f"No network row #{a.name}.")
                return 1
            from .tracker import open_tracker
            row = open_tracker(prof.answers.get("tracker")).get(person.get("role_id") or "") if person.get("role_id") else None
            out(referral_ask_scaffold(person, row, prof.answers))
        else:
            out(network_list(prof, prof.pack()))
            out("\n" + nt.summary())
    except (KeyError, ValueError) as e:
        out(str(e).strip("'"))
        return 1
    return 0


def cmd_pace(a) -> int:
    from .tools import pace
    from .tracker import open_tracker
    prof = _profile()
    out(pace(open_tracker(prof.answers.get("tracker")).rows(), prof.answers))
    return 0


def _measure_settings(prof) -> dict:
    m = prof.policy.get("measure") or {}
    try:
        return {"mature_days": int(m.get("mature_business_days") or 10), "min_n": int(m.get("min_n_to_steer") or 20)}
    except (TypeError, ValueError):
        return {"mature_days": 10, "min_n": 20}


def cmd_measure(a) -> int:
    if not need_me():
        return 1
    from .tools import measure, measure_data
    from .tracker import open_tracker
    prof = _profile()
    tr = open_tracker(prof.answers.get("tracker"))
    rows, events, st = tr.rows(), tr.events(), _measure_settings(prof)
    if a.json:
        out(json.dumps(measure_data(rows, events, **st), indent=1, default=str))
        return 0
    text = measure(rows, events, **st)
    if a.save:
        p = paths.me("measure.md")
        p.write_text(text, encoding="utf-8")
        text += f"\nSaved to {p}.\n"
    out(text)
    return 0


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="callback", description="Callback job search. Commands:\n" +
                                 "\n".join(f"  {k:<10} {v}" for k, v in COMMANDS.items()) +
                                 "\n\nEach command has its own help: callback <command> --help",
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--version", action="version", version=f"callback {__version__}")
    sub = ap.add_subparsers(dest="cmd")
    for name in COMMANDS:
        sub.add_parser(name, help=COMMANDS[name], description=COMMANDS[name])
    p = sub.choices
    from . import essentials, repair, steps, uninstall
    steps.add_arguments(p["next"])
    essentials.add_arguments(p["essentials"])
    repair.add_arguments(p["repair"])
    uninstall.add_arguments(p["uninstall"])
    ap.add_argument("--me", metavar="FOLDER", help="use another personal folder, such as examples/demo-persona-lab")
    for name in ("card", "status"):
        p[name].add_argument("--level", choices=["step_by_step", "some_help", "just_do_it"],
                             help="how much detail (default: your guidance_level)")
    s = p["search"]
    s.add_argument("--max-requests", type=int, default=900, help="stop after this many web requests")
    s.add_argument("--minutes", type=float, default=5, help="time for reading employers' own boards (0 skips them)")
    s.add_argument("--terms", type=int, default=4, help="search terms per board")
    s.add_argument("--only", help="comma list of sources to run")
    s.add_argument("--quiet", action="store_true")
    s.add_argument("--broaden", action="store_true", help="widen title families one tier at a time until enough roles")
    s.add_argument("--tiers", help="tiers to run: core,near,wide (implies --broaden)")
    s.add_argument("--min-kept", type=int, default=15, help="roles wanted before widening stops")
    s.add_argument("--workers", type=int, default=8, help="sources read at the same time")
    s.add_argument("--details", type=int, default=10, help="full descriptions fetched per source (0 is fastest)")
    p["sources"].add_argument("--country", help="comma list of country codes (default: your places.countries)")
    e = p["employers"]
    e.add_argument("action", choices=["build", "pull", "check", "signals"], nargs="?", default="build")
    e.add_argument("--browser", action="store_true", help="pull: read Dayforce portals in a headless browser (read only)")
    e.add_argument("--days", type=int, default=30, help="signals: how far back to look")
    e.add_argument("--csv", help="employer list (default me/employers.csv)")
    e.add_argument("--no-probe", action="store_true", help="do not guess board names on public job APIs")
    e.add_argument("--redetect", action="store_true", help="detect the job system again for every row")
    e.add_argument("--max-requests", type=int, default=300)
    e.add_argument("--details", type=int, default=10, help="pull: full postings read for roles whose titles fit (0 for none)")
    p["packs"].add_argument("action", choices=["list", "show"], nargs="?", default="list")
    p["packs"].add_argument("id", nargs="?")
    p["score"].add_argument("--file", help="a raw.json other than the latest")
    p["score"].add_argument("--no-track", action="store_true")
    p["score"].add_argument("--show-dropped", action="store_true")
    p["score"].add_argument("--limit", type=int, help="pick at most N this run")
    t = p["tailor"]
    t.add_argument("id")
    t.add_argument("--posting", help="file with the posting text")
    t.add_argument("--research", help="one cited line about the employer")
    t.add_argument("--no-pdf", action="store_true")
    t.add_argument("--cover-edited", action="store_true", help="after editing packs/<id>/cover.md: check it again and remake the cover files")
    t.add_argument("--style", choices=["classic", "modern", "compact"])
    t.add_argument("--pages", type=int, help="most pages allowed (default from answers.yaml, else 1)")
    p["proof"].add_argument("--no-pdf", action="store_true")
    p["ats"].add_argument("rest", nargs="*", help="file and options; see callback ats --help")
    q = p["answers"]
    q.add_argument("question")
    q.add_argument("--kind", default="text")
    q.add_argument("--options", help="options separated by |")
    q.add_argument("--country")
    q.add_argument("--region")
    q.add_argument("--lane")
    q.add_argument("--company")
    q.add_argument("--pay", help="the posted pay text")
    q.add_argument("--referrer")
    k = p["track"]
    k.add_argument("action", choices=["list", "add", "update", "verify", "sync", "export", "import"], nargs="?", default="list")
    k.add_argument("id", nargs="?", help="row id (or a file for export/import)")
    k.add_argument("--status")
    k.add_argument("--company")
    k.add_argument("--title")
    k.add_argument("--url")
    k.add_argument("--source")
    k.add_argument("--set", nargs="*", help="field=value pairs")
    k.add_argument("--proof", help="verify: what proves it, e.g. the confirmation email's date and subject")
    k.add_argument("--kind", choices=["email", "page", "screenshot"], help="verify: kind of proof")
    p["dashboard"].add_argument("--open", action="store_true")
    p["digest"].add_argument("--print", action="store_true")
    p["daily"].add_argument("--scheduled", action="store_true")
    p["daily"].add_argument("--evening", action="store_true", help="with --scheduled: only email, drafts and the briefing")
    p["daily"].add_argument("--packs", type=int, help="also make packs for the top N (on the timer: 3)")
    p["daily"].add_argument("--max-requests", type=int, default=900)
    p["daily"].add_argument("--minutes", type=float, default=5, help="time for reading employers' own boards")
    p["daily"].add_argument("--terms", type=int, default=4)
    from .fill.apply import add_arguments as apply_args
    apply_args(p["apply"])
    from .fill.cli import add_arguments as fill_args
    fill_args(p["fill"])
    i = p["inbox"]
    i.add_argument("action", choices=["sync", "codes"], nargs="?", default="sync")
    i.add_argument("--source", choices=["files", "imap", "gmail", "outlook"], help="default preferences.inbox_source, else files")
    i.add_argument("--dir", help="folder of .eml files")
    i.add_argument("--days", type=int, help="how far back (default 14; with --sweep since the last good read)")
    i.add_argument("--sweep", action="store_true", help="short output, no alert: what the timer runs")
    i.add_argument("--add", metavar="FILE", help="a JSON list of emails that the AI tool's own mail connector read in the chat")
    i.add_argument("--folder", default="INBOX", help="IMAP folder")
    i.add_argument("--query", help="Gmail search words")
    i.add_argument("--follow-days", type=int, help="business days before a follow-up is due")
    i.add_argument("--minutes", type=int, default=15, help="codes: how far back")
    i.add_argument("--sender", help="codes: part of the sender, e.g. workday")
    n = p["notify"]
    n.add_argument("--channel", nargs="*")
    n.add_argument("--test", action="store_true", help="send a test message to each channel")
    n.add_argument("--status", action="store_true", help="which channels are set up (names only)")
    n.add_argument("--dry-run", action="store_true", help="show what would be sent where; send nothing")
    k = p["connect"]
    k.add_argument("what", nargs="?", help="email | alerts | ai | check (nothing: what is connected)")
    k.add_argument("name", nargs="?", help="the address, the alert channel, or the AI tool")
    k.add_argument("--route", choices=["app-password", "google", "microsoft", "chat"])
    k.add_argument("--open", action="store_true", help="open the provider's page in the browser too")
    k.add_argument("--here", action="store_true", help="type the secret in this terminal window (for the person, not for an AI)")
    k.add_argument("--host", help="IMAP server, when it is not known")
    k.add_argument("--port", type=int)
    k.add_argument("--client-id", help="your own app registration (not secret)")
    k.add_argument("--tenant", default="common", help="Microsoft: common, consumers or organizations")
    k.add_argument("--wait", type=float, default=60, help="check: seconds to wait for a sign-in")
    k.add_argument("--remove", action="store_true", help="take the sign-in out of the password store")
    k.add_argument("--yes", action="store_true", help="ai: make the change that was shown")
    k.add_argument("--json", action="store_true")
    b = p["briefing"]
    b.add_argument("action", choices=["show", "write", "drafts", "documents"], nargs="?", default="show")
    b.add_argument("--top", type=int, default=3, help="documents: for the best N roles")
    b.add_argument("--no-ai", action="store_true", help="the plain version, without your AI")
    c = p["schedule"]
    c.add_argument("action", choices=["plan", "install", "status", "remove", "stop", "start"], nargs="?", default="plan")
    c.add_argument("--hour", type=int, default=7)
    c.add_argument("--minute", type=int, default=0)
    c.add_argument("--evening", help="HH:MM for the evening inbox sweep")
    c.add_argument("--outreach", help="HH:MM for approved outreach (only if you opted in)")
    c.add_argument("--kind", choices=["launchd", "systemd", "cron", "schtasks"])
    c.add_argument("--yes", action="store_true")
    c.add_argument("--dry-run", action="store_true", help="install: show the files and commands; change nothing")
    o = p["outreach"]
    o.add_argument("action", choices=["list", "draft", "edit", "approve", "open", "sent", "drop", "summary", "send"], nargs="?", default="list")
    o.add_argument("ids", nargs="*")
    o.add_argument("--to")
    o.add_argument("--subject", default="")
    o.add_argument("--body")
    o.add_argument("--channel", default="email")
    o.add_argument("--kind", default="message", choices=["message", "follow_up", "connect"])
    o.add_argument("--job")
    o.add_argument("--go", action="store_true", help="really send (otherwise a dry run)")
    p["interview"].add_argument("id")
    p["interview"].add_argument("--format", choices=["phone", "video", "in_person", "working", "panel", "skills_test"])
    r = p["replies"]
    r.add_argument("action", choices=["list", "draft"], nargs="?", default="list")
    r.add_argument("id", nargs="?")
    r.add_argument("--dir")
    r.add_argument("--kind", default="follow_up", choices=["interview", "assessment", "offer", "rejection", "recruiter", "follow_up",
                                                           "reschedule", "withdraw", "accept", "decline"])
    p["measure"].add_argument("--json", action="store_true", help="every group and call as JSON")
    p["measure"].add_argument("--save", action="store_true", help="also write the report to me/measure.md")
    p["offer"].add_argument("file")
    p["offer"].add_argument("--counter", help="name of the offer to counter")
    p["offer"].add_argument("--ask", type=float, help="the yearly base you want to ask for")
    w = p["network"]
    w.add_argument("action", choices=["list", "add", "update", "due", "draft"], nargs="?", default="list")
    w.add_argument("name", nargs="?", help="add: the person's name; update/draft: their row id")
    w.add_argument("--ask", default="referral", choices=["referral", "intro", "info_chat", "reference", "recruiter", "agency", "union"])
    w.add_argument("--company")
    w.add_argument("--role-id")
    w.add_argument("--relationship")
    w.add_argument("--status", choices=["to_ask", "drafted", "asked", "agreed", "referred", "declined", "no_reply", "thanked"])
    return ap


READS_PICKS = ("next", "status", "track", "score", "daily", "dashboard", "digest", "briefing", "apply", "notify")


def _follow_area() -> None:
    """The places may have changed in a file since the last command, so every command that shows picks looks first."""
    from . import area
    try:
        area.follow()
    except Exception:  # noqa: BLE001  (a damaged file is reported by the command itself)
        pass


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if sys.stdout is not None and sys.stdout.isatty():
        import logging
        logging.disable(logging.CRITICAL)  # a person sees the table of sources, not the libraries' own error lines
    if argv[:1] == ["--me"] and len(argv) > 1:  # callback --me <folder> <command>: the same on every system
        import os
        os.environ["CALLBACK_ME"] = argv[1]
        argv = argv[2:]
    if argv[:1] == ["ats"] and not ({"-h", "--help"} & set(argv[1:2])):
        a = argparse.Namespace(cmd="ats", rest=argv[1:])  # pass every flag straight to the ATS checker
    else:
        parser = build_parser()
        a, extra = parser.parse_known_args(argv)
        if extra and a.cmd in ("fill", "apply") and not any(x.startswith("-") for x in extra):
            slot = "args" if a.cmd == "fill" else "ids"
            setattr(a, slot, list(getattr(a, slot) or []) + extra)  # role ids or labels given after the options
        elif extra:
            parser.error("unrecognized arguments: " + " ".join(extra))
    if not a.cmd:
        build_parser().print_help()
        return 0
    if a.cmd == "track" and a.action == "update" and not a.id:
        out("Which row? python3 -m callback track update <#> --set status=submitted")
        return 1
    fn = globals()["cmd_" + a.cmd]
    try:
        if a.cmd in READS_PICKS:
            _follow_area()
        code = fn(a) or 0
        if a.cmd == "essentials" and not code:  # the search may have moved just now
            _follow_area()
        return code
    except KeyboardInterrupt:
        out("Stopped.")
        return 130
    except Exception as e:  # noqa: BLE001
        from .ui import friendly_error
        for line in friendly_error(e, a.cmd, paths.me_dir()):
            out(line)
        if paths.ROOT.joinpath(".debug").exists():
            raise
        return 1
