"""How each source is doing, remembered between runs in me/source-health.json.

    record(me, report)     after a search: how many openings each source showed, and whether it was blocked
    summary(me)            one line per source: usual, last, state, a plain note
    problems(me)           only the ones that need a look

States: ok, new (too few runs to know what is usual), quiet (well under its usual number, or nothing for three
runs), blocked, failing, off (needs a key or an install). A quiet source usually means the site changed.
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from statistics import median

KEEP = 14
OFF = ("not installed", "needs key")


def _file(me) -> Path:
    return Path(me) / "source-health.json"


def load(me) -> dict:
    try:
        d = json.loads(_file(me).read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def left_out(rows: list[dict], sample: int = 25) -> tuple[list[dict], str]:
    """What a search did not keep: groups with a count and a sample of titles, and the same in plain words."""
    by: dict[str, list[dict]] = {}
    for r in rows:
        why = str(r.get("left_out") or "")
        by.setdefault("another job (left out by your pack)" if why.startswith("another job") else why, []).append(r)
    groups = []
    for why, rs in sorted(by.items(), key=lambda kv: -len(kv[1])):
        titles = list(dict.fromkeys(str(r.get("title") or "") for r in rs))
        groups.append({"why": why, "count": len(rs), "sample": [{k: r.get(k) for k in ("title", "company", "location", "url")} for r in rs[:sample]],
                       "titles": titles[:sample]})
    if not groups:
        return [], ""
    text = [f"Left out {len(rows)} openings (samples in left-out.json):"]
    for g in groups[:6]:
        text.append(f"- {g['count']}: {g['why']}. For example: {'; '.join(t[:60] for t in g['titles'][:3])}")
    text.append("If one of these should count, add its title to your search.")
    return groups, "\n".join(text)


def record(me, report: dict, today: str | None = None) -> dict:
    data = load(me)
    day = today or date.today().isoformat()
    own = [r for r in report.values() if r.get("own_board") and r.get("status") != "later"]
    report = {k: v for k, v in report.items() if not v.get("own_board")}
    if own:  # one line for all employer boards; grow.py keeps the detail for each
        report["employers' own boards"] = {"status": "ok" if any(r.get("status") == "ok" for r in own) else "error",
                                           "found": sum(r.get("found") or 0 for r in own), "kept": sum(r.get("kept") or 0 for r in own)}
    for name, r in (report or {}).items():
        st = str(r.get("status") or "")
        if name == "pasted" or st == "by hand":
            continue
        runs = data.setdefault(name, [])
        runs.append({"day": day, "found": int(r.get("found") or 0), "kept": int(r.get("kept") or 0), "status": st,
                     "note": str(r.get("note") or "")[:120]})
        del runs[:-KEEP]
    f = _file(me)
    try:
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(data, indent=1), encoding="utf-8")
    except OSError:
        pass
    return data


def _state(runs: list[dict]) -> tuple[str, int, str]:
    last = runs[-1]
    good = [r["found"] for r in runs[:-1] if r["status"] == "ok"]
    usual = int(median(good)) if good else last["found"]
    if last["status"] in OFF:
        return "off", usual, last.get("note", "")
    if last["status"] == "blocked":
        n = next((i for i, r in enumerate(reversed(runs)) if r["status"] != "blocked"), len(runs))
        return "blocked", usual, f"refused automated reading{f' {n} runs in a row' if n > 1 else ''}; it is left alone for now"
    if last["status"] != "ok":
        return "failing", usual, last.get("note") or "did not answer"
    if len(runs) >= 3 and all(r["found"] == 0 for r in runs[-3:]):
        return "quiet", usual, "nothing for three runs; check it by hand"
    if len(good) >= 3 and usual >= 8 and last["found"] < usual * 0.25:
        return "quiet", usual, f"showed {last['found']}, usually about {usual}; the site may have changed"
    return ("ok" if len(good) >= 3 else "new"), usual, ""


def summary(me) -> list[dict]:
    out = []
    for name, runs in sorted(load(me).items()):
        if runs:
            state, usual, note = _state(runs)
            out.append({"source": name, "state": state, "usual": usual, "last": runs[-1]["found"], "day": runs[-1]["day"], "note": note})
    return out


def problems(me) -> list[dict]:
    return [s for s in summary(me) if s["state"] in ("quiet", "blocked", "failing")]


def lines(me) -> str:
    """For `status`: one sentence per source that needs a look, or one line when all is well."""
    s = summary(me)
    if not s:
        return ""
    bad = problems(me)
    head = f"Job sources: {len([x for x in s if x['state'] in ('ok', 'new')])} working"
    if not bad:
        return head + "."
    return head + f", {len(bad)} to look at.\n" + "\n".join(f"- {b['source']}: {b['state']}. {b['note']}" for b in bad)
