"""When the person moves the search, picks from the earlier area step aside, and come back if the search does.

Only a plain, untouched pick is ever set aside: found by the search, status still `found`, and nothing in the tracker, the
event log, me/packs, the forms, the drafts or the saved email says that the person did anything with it. In doubt it stays.
The row is kept whole. Its status becomes `outside_area`, and the event log says why.
"""
from __future__ import annotations

import json
import re

from . import paths
from .tracker import OUTSIDE

# Columns that only fill up when somebody works on a role.
_TOUCHED = ("resume_file", "cover_file", "resume_variant", "ats_score", "keyword_coverage", "submitted_at", "submitted_via", "evidence_kind",
            "evidence_ref", "follow_up_at", "reply_at", "reply_kind", "contact", "needs_you", "account_secret_name")


def _json(p, empty):
    try:
        got = json.loads(p.read_text(encoding="utf-8"))
        return got if isinstance(got, type(empty)) else empty
    except (OSError, ValueError):
        return empty


def _by_person(e: dict) -> bool:
    """Did somebody work on the role? The search itself writes `area`, `found` with the job's name and `update` with "search:"
    in front; an edit is logged as JSON. A log from before that mark reads as an edit, so such a pick stays open."""
    kind = str(e.get("kind") or "")
    return kind != "area" and not (kind in ("found", "update") and not str(e.get("detail") or "").startswith("{"))


# The search puts the pay in the notes ("$22 - $26 an hour"). Anything more was written by somebody.
_PAY_WORDS = re.compile(r"\b(cad?|usd?|aud?|gbp|eur|nzd|per|an?|hour(ly)?|hrs?|year(ly)?|yr|annual(ly)?|annum|month(ly)?|week(ly)?|day|daily|to|from|up|plus|and|"
                        r"base|pay|salary|wage|rate|compensation|range|is|k)\b|\d+k\b|[\W\d_]", re.I)


def outside(job: dict, pol: dict) -> bool:
    """Is this job clearly out of the places the search covers now?"""
    from . import where
    from .score import pick_lane
    sc = pol.get("scoring") or {}
    lanes = sc.get("lanes") or []
    if not lanes or sc.get("off_lane", "drop") != "drop" or not (str(job.get("location") or "").strip() or job.get("remote")):
        return False
    lane = pick_lane(job, lanes)
    return lane is None or bool(lane.get("remote") and lane.get("country") and where.remote_open(job, lane["country"], pol.get("home_region"))[0] == "closed")


class _Files:
    """What else in me/ speaks about a role. Read once, and only when a row is about to change."""

    def __init__(self, tr):
        from . import inbox, outreach
        from .tools import NetworkTracker
        self.picks = [p for f in sorted(paths.me("runs").glob("*/selected.json")) for p in _json(f, []) if isinstance(p, dict)]
        self.busy = {str(e.get("application_id")) for e in tr.events() if _by_person(e)}
        self.busy |= set(_json(paths.me("apply", "state.json"), {}).get("roles") or {})
        self.busy |= {str(i.get("job_id")) for i in outreach.load()} | {str(m.get("id")) for m in inbox.saved_mail()}
        self.busy |= {str(n.get("role_id")) for n in NetworkTracker().rows()}
        self.busy |= {d.name for d in paths.me("packs").glob("*") if d.is_dir() and any(d.iterdir())}

    def job(self, row: dict) -> dict:
        """The row as the search saw it: the tracker does not keep which countries a remote job is open to."""
        got = next((p for p in reversed(self.picks) if p.get("dedupe_key") == row.get("dedupe_key") and p.get("location") == row.get("location")), {})
        return {**got, **{k: row[k] for k in ("title", "company", "location", "country")}, "remote": _remote(row) or got.get("remote")}

    def touched(self, row: dict) -> bool:
        if str(row["id"]) in self.busy or row.get("verified") == "yes" or any(row.get(c) for c in _TOUCHED):
            return True
        note = str(row.get("notes") or "").strip()
        return bool(_PAY_WORDS.sub("", note)) and note not in {str(p.get("pay") or "").strip() for p in self.picks}


def _remote(row: dict) -> bool:
    return row.get("mode") == "remote"


def follow(prof=None, tr=None) -> dict[str, tuple[str, str]]:
    """Bring the untouched picks in line with the places the search covers now. {id: (new status, why)}."""
    if not paths.me("answers.yaml").is_file() or paths.ROOT / "examples" in paths.me_dir().resolve().parents:
        return {}
    from .profile import load
    from .tracker import open_tracker
    prof = prof or load(paths.me_dir())
    tr = tr or open_tracker(prof.answers.get("tracker"))
    rows = [r for r in tr.rows() if r.get("status") == OUTSIDE or r.get("status") == "found" and r.get("fit_score") and r.get("source") != "manual"]
    if not rows:
        return {}
    pol = prof.scoring_policy()
    lanes = (pol.get("scoring") or {}).get("lanes") or []
    names = ", ".join(dict.fromkeys(str(l.get("place") or l.get("name") or "") for l in lanes))[:120]
    files, change = None, {}
    for r in rows:
        out = outside({**r, "remote": _remote(r)}, pol)
        if not out and r["status"] == "found":
            continue
        files = files or _Files(tr)
        aside = out and outside(files.job(r), pol) and not files.touched(r)
        if aside and r["status"] == "found":
            change[r["id"]] = (OUTSIDE, f"set aside: {r.get('location') or 'remote'} is outside the area you search now ({names})")
        elif not aside and r["status"] == OUTSIDE:
            change[r["id"]] = ("found", f"open again: {'you worked on it' if out else 'the search covers ' + (r.get('location') or 'it') + ' again'}")
    if change:
        tr.set_area(change)
    return change


def line(rows: list[dict]) -> str:
    """One sentence about what is set aside, or ''."""
    n = sum(r.get("status") == OUTSIDE for r in rows)
    if not n:
        return ""
    return (f"{n} earlier pick{'s are' if n > 1 else ' is'} set aside, outside the area you search now: callback track --status {OUTSIDE}. "
            f"{'They come' if n > 1 else 'It comes'} back when the search covers that place again. To keep one anyway: callback track update <#> --status shortlisted")


def open_only(jobs: list[dict], rows: list[dict]) -> list[dict]:
    """Search results without the ones that are set aside."""
    gone = {str(r.get(k)) for r in rows if r.get("status") == OUTSIDE for k in ("id", "dedupe_key")}
    return [j for j in jobs if str(j.get("id") or j.get("dedupe_key") or "") not in gone]
