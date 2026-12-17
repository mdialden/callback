"""Smaller tools: interview prep, reply sorting, offer compare, network list, pace, measure.

Each one works from me/ files and returns plain text or tables. Writing the person's words (answers to
interview questions, replies, negotiation lines) is the agent's job in the chat; these give it the facts,
the structure and the numbers so it never invents them.
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta

from . import paths, yamlite
from .inbox import classify
from .profile import Profile

# ---------------------------------------------------------------- interview

COMMON_QUESTIONS = [
    "Tell me about yourself.",
    "Why do you want this role?",
    "Why are you leaving (or why did you leave) your last job?",
    "Tell me about a time something went wrong at work and what you did.",
    "Tell me about a time you disagreed with a coworker or manager.",
    "What is your biggest strength for this work?",
    "What are you working to get better at?",
    "What pay are you looking for?",
    "When can you start?",
    "What questions do you have for us?",
]


def interview_sheet(prof: Profile, job: dict, pack_topics: list[str] | None = None) -> str:
    """A one-page cheat sheet: the role, stories drawn only from the record, practical answers, questions to ask."""
    rec = prof.record
    posting = (job.get("description") or "").lower()
    stories = []
    for j in rec.jobs:
        for r in j.results:
            score = sum(1 for w in set(re.findall(r"[a-z]{4,}", r.lower())) if w in posting)
            stories.append((score, f"{r} ({j.title}, {j.employer})"))
    stories.sort(key=lambda t: -t[0])
    sched = prof.answers.get("schedule") or {}
    pay = prof.answers.get("pay") or {}
    lines = [f"# Interview sheet: {job.get('title')} at {job.get('company')}", "",
             "## Your proof (from your record; say these in your own words)", ""]
    lines += [f"- {s}" for _, s in stories[:5]] or ["- Add results to your record first (/record)."]
    lines += ["", "## Questions to expect", ""]
    lines += [f"- {q}" for q in COMMON_QUESTIONS + [f"Tell me about your experience with {t}." for t in (pack_topics or [])[:5]]]
    lines += ["", "## Practical answers you already gave", ""]
    if sched.get("earliest_start"):
        lines.append(f"- Start: {sched['earliest_start']}")
    if pay.get("target"):
        lines.append(f"- Pay you aim for: {pay['target']}")
    if pay.get("floor_say_aloud") or pay.get("floor"):
        lines.append("- Your floor stays private unless you choose to say it.")
    lines += ["", "## Questions to ask them", "",
              "- What does a good first 90 days look like in this role?",
              "- What is the hardest part of the job right now?",
              "- How is the team set up, and who would I work with most?",
              "- What are the next steps, and when should I expect to hear back?"]
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------- replies

REPLY_ACTIONS = {
    "interview": "Answer within a day with two or three times that work; confirm the format and who you will meet.",
    "assessment": "Note the deadline in the tracker; block time to do it; ask for any accommodation you need.",
    "offer": "Thank them, ask for it in writing, and say when you will reply. Run /offer before saying yes.",
    "rejection": "Optional: a two-line thank-you asking to be kept in mind. Mark the row rejected.",
    "recruiter": "Ask for the employer, pay range and location before sharing a resume.",
    "confirmation": "Nothing to do: it is now marked confirmed in the tracker.",
    "otp": "Use the code on the page you opened; never send it to anyone.",
    "other": "Read it yourself; Callback is not sure what it is.",
}


def sort_replies(messages: list[dict]) -> list[dict]:
    order = ["offer", "interview", "assessment", "recruiter", "rejection", "confirmation", "otp", "other"]
    out = [{**m, "kind": m.get("kind") or classify(m)} for m in messages]
    for m in out:
        m["action"] = REPLY_ACTIONS[m["kind"]]
    return sorted(out, key=lambda m: order.index(m["kind"]))


# ---------------------------------------------------------------- offer

def _num(v) -> float:
    m = re.search(r"[\d,.]+", str(v or "").replace(",", ""))
    return float(m.group(0)) if m else 0.0


def offer_compare(offers: list[dict], hours_per_week: float = 40) -> tuple[str, list[dict]]:
    """offers: {name, base, unit (year|hour), bonus, benefits_value, commute_minutes_day, pto_days, notes}.
    Returns a table of yearly value and the effective hourly rate after commute."""
    rows = []
    for o in offers:
        base = _num(o.get("base"))
        yearly = base * hours_per_week * 52 if str(o.get("unit", "year")).startswith("h") else base
        total = yearly + _num(o.get("bonus")) + _num(o.get("benefits_value"))
        commute_h = _num(o.get("commute_minutes_day")) / 60 * 5 * 48
        work_h = hours_per_week * 48 + commute_h
        rows.append({**o, "yearly": round(yearly), "total": round(total), "per_hour_incl_commute": round(total / work_h, 2) if work_h else 0})
    rows.sort(key=lambda r: -r["total"])
    t = ["| Offer | Base per year | Total per year | Per hour incl. commute | Time off | Notes |", "|---|---|---|---|---|---|"]
    t += [f"| {r.get('name')} | {r['yearly']:,} | {r['total']:,} | {r['per_hour_incl_commute']} | {r.get('pto_days') or ''} | {r.get('notes') or ''} |" for r in rows]
    return "\n".join(t), rows


# ---------------------------------------------------------------- network

def network_list(prof: Profile, pack: dict | None = None) -> str:
    """People and places that hire in this field: from the pack's channels plus the person's own references."""
    lines = ["# Network list", ""]
    ch = (pack or {}).get("channels") or {}
    for k in ("agencies", "unions_and_dispatch", "events", "community_and_nonprofit_boards", "schools_and_apprenticeship"):
        v = ch.get(k) if isinstance(ch, dict) else None
        if v:
            lines += [f"## {k.replace('_', ' ').capitalize()}", ""] + [f"- {x if isinstance(x, str) else x.get('name', x)}" for x in v] + [""]
    refs = prof.answers.get("references") or []
    if isinstance(refs, list) and refs:
        lines += ["## People who know your work (ask before naming them)", ""]
        lines += [f"- {r.get('name')}: {r.get('relationship') or ''}" for r in refs if isinstance(r, dict) and r.get("name")]
    for j in prof.record.jobs:
        lines.append(f"- Former coworkers at {j.employer}: who moved to employers you want?")
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------- pace and measure

def _week(d: str) -> str:
    try:
        dt = datetime.fromisoformat(d[:10]).date()
    except ValueError:
        return ""
    return (dt - timedelta(days=dt.weekday())).isoformat()


def pace(rows: list[dict], answers: dict, today: date | None = None) -> str:
    today = today or date.today()
    goal = answers.get("goal") or {}
    target = int(_num(goal.get("applications_per_week")) or 5)
    wk = (today - timedelta(days=today.weekday())).isoformat()
    done = sum(1 for r in rows if r.get("submitted_at") and _week(r["submitted_at"]) == wk)
    left = max(0, target - done)
    days_left = 7 - today.weekday()
    easy = max(1, target // 2)
    return (f"This week: {done} of {target} sent. {left} to go in {days_left} day(s)"
            f"{f', about {-(-left // days_left)} a day' if left else ''}.\n"
            f"Easy-week option: aim for {easy} and spend the rest on one interview prep or one referral ask.")


def measure(rows: list[dict], events: list[dict] | None = None, mature_days: int = 10, min_n: int = 20,
            today: date | None = None) -> str:
    """Reply rate by role family (tier/lane) and by source, only on applications old enough to have answers."""
    today = today or date.today()
    mature = [r for r in rows if r.get("submitted_at") and
              (today - datetime.fromisoformat(r["submitted_at"][:10]).date()).days >= mature_days]
    if not mature:
        return "Nothing to measure yet: applications need about %d days before reply rates mean anything." % mature_days
    out = []
    for dim in ("source", "lane", "tier"):
        g = defaultdict(lambda: [0, 0])
        for r in mature:
            k = r.get(dim) or "(none)"
            g[k][0] += 1
            g[k][1] += r.get("status") in ("interview", "offer") or r.get("reply_kind") in ("interview", "assessment", "offer")
        out += [f"## By {dim}", "", "| Group | Sent | Replies | Rate |", "|---|---|---|---|"]
        out += [f"| {k} | {n} | {y} | {y / n:.0%} |" for k, (n, y) in sorted(g.items(), key=lambda kv: -kv[1][0])]
        out.append("")
    if len(mature) < min_n:
        out.append(f"Only {len(mature)} mature applications; under {min_n}, treat these as hints, not decisions.")
    return "\n".join(out)


def status_counts(rows: list[dict]) -> Counter:
    return Counter(r.get("status") or "found" for r in rows)


def load_pack(field_id: str) -> dict:
    p = paths.ROOT / "packs" / "professions" / f"{field_id}.yaml"
    return yamlite.load_file(p) if p.is_file() else {}
