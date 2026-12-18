"""Smaller tools: interview prep, reply scaffolds, offer compare and counter, network and referral asks, pace, measure.

Each one works from me/ files and returns plain text, tables or numbers. Writing the person's words (answers to
interview questions, replies, negotiation lines) is the agent's job in the chat, with the person; these give it
the facts, the structure and the numbers so it never invents them. Slots the person must fill look like
[in your words: ...]. Nothing here sends anything.
"""
from __future__ import annotations

import csv
import re
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

from . import paths, yamlite
from .inbox import classify
from .profile import Profile

SLOT = "[in your words: {}]"


def _slot(what: str) -> str:
    return SLOT.format(what)


def _guidance(prof_or_answers) -> str:
    if isinstance(prof_or_answers, Profile):
        return prof_or_answers.guidance
    pref = (prof_or_answers or {}).get("preferences") or {}
    return str(pref.get("guidance_level") or "some_help").replace(" ", "_")


def _usable(line: str) -> bool:
    """Same rule as the resume build: no estimates, skipped gaps or notes to self."""
    low = line.lower()
    return bool(line.strip()) and not re.search(
        r"\bestimate\b|not used in writing|needs_you|needs you|skipped|\bunverified\b|^numbers?:", low)


def _words(text: str) -> set[str]:
    return set(re.findall(r"[a-z][a-z+#.-]{3,}", (text or "").lower()))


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

FORMAT_TIPS = {
    "phone": "Quiet room, phone charged, the posting and this sheet in front of you.",
    "video": "Test the link and camera 15 minutes early; plain background; look at the camera when you answer.",
    "in_person": "Plan the route and arrive 10 minutes early; bring two printed resumes, ID and any certificates.",
    "working": "Ask what to wear and bring (boots, PPE, tools, scrubs) and whether the shift is paid.",
    "panel": "Answer the person who asked, then include the others; write down names as they introduce themselves.",
    "skills_test": "Ask what the test covers, how long it is and what you may use.",
}

QUESTIONS_TO_ASK = [
    "What does a good first 90 days look like in this role?",
    "What is the hardest part of the job right now?",
    "How is the team set up, and who would I work with most?",
    "What are the next steps, and when should I expect to hear back?",
]


def company_brief_scaffold(job: dict) -> list[str]:
    """Headings for a short employer brief. Every line the agent fills needs a source link; blank stays blank."""
    c = job.get("company") or "the employer"
    return [f"## {c}: brief (fill each line from their own site or a cited source; leave blank if unknown)", "",
            "- What they do, in one line: [source]",
            "- Size and where they work (sites, clinics, stores, regions): [source]",
            "- Who they serve (customers, patients, clients): [source]",
            "- Recent news worth knowing (last 12 months): [source]",
            "- What they say they value (mission, values page): [source]",
            "- How this role fits (team, shift, who it reports to, from the posting): [posting]",
            "- People you may meet (names and roles, if they told you): [invite email]",
            "- Pay, schedule and benefits stated in the posting: [posting]", ""]


def likely_questions(job: dict, pack: dict | None = None, limit: int = 18) -> list[tuple[str, str]]:
    """(question, why) pairs: profession pack topics and screening questions, then posting needs, then the common set."""
    pack = pack or {}
    posting = (job.get("description") or "").lower()
    out: list[tuple[str, str]] = []
    for t in pack.get("interview_topics") or []:
        out.append((f"Tell me about a time you dealt with {t}.", "common in this field"))
    for q in pack.get("screening_questions") or []:
        ask = q.get("ask") if isinstance(q, dict) else str(q)
        if ask:
            out.append((ask, "screening question in this field"))
    kw = pack.get("keyword_weights") or {}
    hits = sorted((k for k in kw if str(k).lower() in posting), key=lambda k: -float(kw[k] or 0))
    for k in hits[:5]:
        out.append((f"What is your experience with {k}?", "named in the posting"))
    for lic in pack.get("licences") or []:
        name = lic.get("name") if isinstance(lic, dict) else str(lic)
        if name and any(w in posting for w in _words(name) if len(w) > 4):
            out.append((f"Do you hold {name}, and is it current?", "named in the posting"))
    out += [(q, "asked in most interviews") for q in COMMON_QUESTIONS]
    seen, uniq = set(), []
    for q, why in out:
        if q.lower() not in seen:
            seen.add(q.lower())
            uniq.append((q, why))
    return uniq[:limit]


def star_stories(prof: Profile, job: dict, limit: int = 5) -> list[dict]:
    """Stories from the record only. Result is the record line as written; situation and action come from the same
    job's facts. Parts the record does not hold are left as questions for the person, never filled in."""
    posting = _words(job.get("description") or "")
    out = []
    for j in prof.record.jobs:
        for r in j.results:
            if not _usable(r):
                continue
            match = sorted(_words(r) & posting)
            duty = next((d for d in j.duties if _usable(d) and (_words(d) & _words(r))), "")
            out.append({"score": len(match), "job": f"{j.title}, {j.employer}".strip(", "),
                        "situation": f"{j.title} at {j.employer}" + (f" ({j.start} to {j.end or 'now'})" if j.start else ""),
                        "task": _slot("what needed doing and why it mattered"),
                        "action": duty or _slot("the steps you took yourself"),
                        "result": r, "matches": match[:6]})
    out.sort(key=lambda s: -s["score"])
    return out[:limit]


def interview_pack(prof: Profile, job: dict, pack: dict | None = None, fmt: str = "") -> str:
    """A prep pack: company brief scaffold, likely questions, true stories, practical answers, questions to ask."""
    g = prof.guidance
    sched = prof.answers.get("schedule") or {}
    pay = prof.answers.get("pay") or {}
    L = [f"# Interview prep: {job.get('title')} at {job.get('company')}", ""]
    if g == "step_by_step":
        L += ["How to use this: read the brief, then practise one question at a time out loud. "
              "Use your own words; the stories below are only reminders of what really happened.", ""]
    L += company_brief_scaffold(job)
    L += ["## Your proof (from your record; say these in your own words)", ""]
    stories = star_stories(prof, job)
    if not stories:
        L += ["- No checked results in your record yet. Add some with /record before the interview.", ""]
    for s in stories:
        L += [f"### {s['job']}", f"- Situation: {s['situation']}", f"- Task: {s['task']}",
              f"- Action: {s['action']}", f"- Result: {s['result']}"]
        if s["matches"] and g != "just_do_it":
            L.append(f"- Fits the posting on: {', '.join(s['matches'])}")
        L.append("")
    L += ["## Questions to expect", ""]
    qs = likely_questions(job, pack)
    L += [f"- {q}" + ("" if g == "just_do_it" else f" ({why})") for q, why in qs]
    L += ["", "## Practical answers you already gave", ""]
    if sched.get("earliest_start"):
        L.append(f"- Start: {sched['earliest_start']}")
    if pay.get("target"):
        L.append(f"- Pay you aim for: {pay['target']}")
    if pay.get("floor_say_aloud") or pay.get("floor"):
        L.append("- Your floor stays private unless you choose to say it.")
    if not (sched.get("earliest_start") or pay.get("target")):
        L.append("- Start date and pay target are not in your answers yet; decide them before the call.")
    L += ["", "## Questions to ask them", ""] + [f"- {q}" for q in QUESTIONS_TO_ASK]
    tip = FORMAT_TIPS.get(fmt.replace(" ", "_").lower()) if fmt else ""
    if tip:
        L += ["", "## On the day", "", f"- {tip}"]
    return "\n".join(L) + "\n"


def interview_sheet(prof: Profile, job: dict, pack_topics: list[str] | None = None) -> str:
    """Older entry point: a prep pack from a list of topics."""
    return interview_pack(prof, job, {"interview_topics": pack_topics or []})


# ---------------------------------------------------------------- replies

def sort_replies(messages: list[dict]) -> list[dict]:
    """Replies in the order to deal with them, each with a next step. One classifier: inbox.classify_detail.
    A kind already set on a message (from an earlier inbox run) is kept."""
    from .inbox import REPLY_ACTIONS, SORT_ORDER, classify_detail
    out = []
    for m in messages:
        kind = m.get("kind")
        why = m.get("why", "")
        if kind not in REPLY_ACTIONS:
            d = classify_detail(m)
            kind, why = d["kind"], d["why"]
        out.append({**m, "kind": kind, "why": why, "action": REPLY_ACTIONS[kind]})
    return sorted(out, key=lambda m: SORT_ORDER.index(m["kind"]))


REPLY_SCAFFOLDS = {
    "interview": ["Thank you for the invitation to interview for the {title} role.",
                  "I can do {times}.", "Could you confirm the format (phone, video or in person) and who I will meet?",
                  "{close}"],
    "assessment": ["Thank you for sending the assessment for the {title} role.",
                   "I will complete it by {deadline}.", "{accommodation}", "{close}"],
    "offer": ["Thank you for the offer for the {title} role. {feeling}",
              "Could you send the full offer in writing, including pay, schedule, benefits and start date?",
              "I will reply by {reply_by}.", "{close}"],
    "rejection": ["Thank you for letting me know, and for considering me for the {title} role.",
                  "If a similar role opens, I would be glad to hear from you.", "{close}"],
    "recruiter": ["Thank you for reaching out.", "Before I share my resume, could you tell me the employer, the pay range, "
                  "the location and whether the role is permanent, contract or casual?", "{close}"],
    "follow_up": ["I applied for the {title} role on {submitted}. I wanted to check where things stand.",
                  "{one_line_fit}", "{close}"],
    "reschedule": ["I need to move our interview for the {title} role. {reason}", "I can do {times}.",
                   "Sorry for the change, and thank you for understanding.", "{close}"],
    "withdraw": ["Thank you for your time on the {title} role.", "I would like to withdraw my application. {reason}",
                 "{close}"],
    "accept": ["I am pleased to accept the offer for the {title} role.",
               "I confirm the terms in the written offer dated {offer_date}.", "My start date will be {start}.", "{close}"],
    "decline": ["Thank you for the offer for the {title} role.", "After thinking it over, I have decided not to accept. {reason}",
                "{close}"],
}


def reply_scaffold(kind: str, row: dict, answers: dict | None = None) -> str:
    """A reply skeleton for one tracker row. Known facts are filled; everything else is a slot for the person.
    The person reviews and sends it themselves."""
    k = kind if kind in REPLY_SCAFFOLDS else "follow_up"
    answers = answers or {}
    ident = answers.get("identity") or {}
    name = ident.get("preferred_name") or ident.get("legal_name") or ""
    contact = row.get("contact") or ""
    facts = {
        "title": row.get("title") or _slot("the role"),
        "times": _slot("two or three days and times that work"),
        "deadline": _slot("the date you will finish"),
        "accommodation": _slot("any accommodation you need, or delete this line"),
        "feeling": _slot("one line on how you feel about it"),
        "reply_by": _slot("the date you will answer"),
        "submitted": (row.get("submitted_at") or "")[:10] or _slot("the date you applied"),
        "one_line_fit": _slot("one true line from your record on why you fit"),
        "reason": _slot("a short reason, or delete this line"),
        "offer_date": _slot("date on the offer letter"),
        "start": _slot("start date you agreed"),
        "close": f"Best regards,\n{name}" if name else "Best regards,\n" + _slot("your name"),
    }
    greet = f"Hello {contact.split('<')[0].strip()}," if contact and "@" not in contact.split("<")[0] else "Hello,"
    subject = {"follow_up": f"Following up: {row.get('title', '')} application",
               "withdraw": f"Withdrawing my application: {row.get('title', '')}"}.get(k, f"Re: {row.get('title', '')}")
    body = "\n\n".join(line.format(**facts) for line in REPLY_SCAFFOLDS[k])
    note = ("Check every slot, then send it yourself. Callback does not send replies."
            if k not in ("accept", "decline") else
            "Only you accept or decline. Read the written offer first; send this yourself when you are sure.")
    return f"Subject: {subject.strip()}\n\n{greet}\n\n{body}\n\n---\n{note}\n"


# ---------------------------------------------------------------- offer

def _num(v) -> float:
    s = str(v if v is not None else "").replace(",", "")
    m = re.search(r"-?\d+(\.\d+)?", s)
    if not m:
        return 0.0
    n = float(m.group(0))
    if re.search(r"\d\s*[kK]\b", s):
        n *= 1000
    return n


UNIT_YEAR = {"h": None, "d": None, "w": 52, "b": 26, "s": 24, "m": 12, "y": 1}  # hour, day, week, biweekly, semimonthly, month, year


def _yearly(base: float, unit: str, hours: float, days_per_week: float = 5) -> float:
    u = (unit or "year").lower()[:1]
    if u == "h":
        return base * hours * 52
    if u == "d":
        return base * days_per_week * 52
    return base * (UNIT_YEAR.get(u) or 1)


def offer_value(o: dict, hours_per_week: float = 40) -> dict:
    """One offer in yearly numbers.

    Fields (all optional except base): base, unit (year | month | biweekly | week | day | hour), hours_per_week,
    bonus (amount, or "10%" of base), signing_bonus (year one only), equity_total + vest_years (paper value, shown
    apart), retirement_match ("4%" of base, or amount), benefits_value (yearly, what they would cost you),
    shift_premium_hourly, overtime_hours_week, pto_days, commute_minutes_day (round trip), commute_cost_day,
    onsite_days_week, notes.
    """
    hrs = _num(o.get("hours_per_week")) or hours_per_week
    base_y = _yearly(_num(o.get("base")), str(o.get("unit") or "year"), hrs)
    bonus_raw = str(o.get("bonus") or "")
    bonus = base_y * _num(bonus_raw) / 100 if "%" in bonus_raw else _num(bonus_raw)
    match_raw = str(o.get("retirement_match") or "")
    match = base_y * _num(match_raw) / 100 if "%" in match_raw else _num(match_raw)
    hourly = base_y / (hrs * 52) if hrs else 0
    premium = _num(o.get("shift_premium_hourly")) * hrs * 52
    overtime = _num(o.get("overtime_hours_week")) * hourly * 1.5 * 50
    benefits = _num(o.get("benefits_value"))
    vest = _num(o.get("vest_years")) or 4
    equity_y = _num(o.get("equity_total")) / vest if o.get("equity_total") else 0
    days_onsite = _num(o.get("onsite_days_week")) if o.get("onsite_days_week") not in (None, "") else 5
    work_weeks = 48
    commute_h = _num(o.get("commute_minutes_day")) / 60 * days_onsite * work_weeks
    commute_cost = _num(o.get("commute_cost_day")) * days_onsite * work_weeks
    cash = base_y + bonus + premium + overtime
    steady = cash + match + benefits - commute_cost
    year_one = steady + _num(o.get("signing_bonus"))
    work_h = hrs * work_weeks + _num(o.get("overtime_hours_week")) * 50 + commute_h
    return {"name": o.get("name") or "", "base_year": round(base_y), "bonus": round(bonus), "extra_pay": round(premium + overtime),
            "retirement": round(match), "benefits": round(benefits), "commute_cost": round(commute_cost),
            "commute_hours_year": round(commute_h), "steady_total": round(steady), "year_one_total": round(year_one),
            "equity_per_year": round(equity_y), "per_hour_incl_commute": round(steady / work_h, 2) if work_h else 0,
            "pto_days": o.get("pto_days") or "", "notes": o.get("notes") or ""}


def offer_compare(offers: list[dict], hours_per_week: float = 40, floor: float | None = None) -> tuple[str, list[dict]]:
    """Table of yearly value per offer, ranked by steady yearly total (cash, match and benefits, less commute cost).
    Equity is shown apart as paper value: it is not cash until it vests and can be sold."""
    rows = []
    for o in offers:
        v = offer_value(o, hours_per_week)
        rows.append({**o, **v, "yearly": v["base_year"], "total": v["steady_total"]})
    rows.sort(key=lambda r: -r["total"])
    t = ["| Offer | Base per year | Bonus | Extra pay | Retirement | Benefits | Commute cost | Total per year | Year one | "
         "Equity per year (paper) | Per hour incl. commute | Time off | Notes |", "|" + "---|" * 13]
    for r in rows:
        t.append(f"| {r['name']} | {r['base_year']:,} | {r['bonus']:,} | {r['extra_pay']:,} | {r['retirement']:,} | "
                 f"{r['benefits']:,} | {r['commute_cost']:,} | {r['total']:,} | {r['year_one_total']:,} | "
                 f"{r['equity_per_year']:,} | {r['per_hour_incl_commute']} | {r['pto_days']} | {r['notes']} |")
    if floor:
        under = [r["name"] for r in rows if r["base_year"] < floor]
        if under:
            t.append(f"\nUnder your floor of {floor:,.0f} a year: {', '.join(under)}.")
    return "\n".join(t), rows


def counter_scaffold(offer: dict, answers: dict | None = None, other_offers: list[dict] | None = None,
                     ask: float | None = None) -> str:
    """Counter-offer numbers and a message skeleton. The ask comes from the person (pay.target, or `ask`) or from a
    better written offer they hold; no market figures are invented. Market pay needs a cited source (playbook 18)."""
    answers = answers or {}
    pay = answers.get("pay") or {}
    mine = offer_value(offer)
    target = ask or _num(pay.get("target"))
    basis = "your target pay" if target else ""
    if not target and other_offers:
        best = max((offer_value(o) for o in other_offers), key=lambda v: v["base_year"])
        if best["base_year"] > mine["base_year"]:
            target, basis = best["base_year"], f"your written offer from {best['name'] or 'another employer'}"
    L = [f"# Counter: {offer.get('name') or 'this offer'}", "",
         f"- Their base: {mine['base_year']:,} a year. Total per year: {mine['steady_total']:,}."]
    if target:
        gap = target - mine["base_year"]
        L.append(f"- Ask: {target:,.0f} a year ({basis}); {gap:+,.0f} on base ({gap / mine['base_year']:+.0%})."
                 if mine["base_year"] else f"- Ask: {target:,.0f} a year ({basis}).")
    else:
        L.append("- Ask: " + _slot("the number you want; add a cited market figure or another written offer if you have one"))
    L += ["- If base cannot move, other things to ask for: signing bonus, start date, extra time off, schedule, "
          "remote days, training budget, a pay review at 6 months.", "",
          "## Message", "", "Hello,", "",
          f"Thank you for the offer for the {offer.get('title') or _slot('role')} role. "
          + _slot("one line on why you want to join"), "",
          (f"Based on {basis}, I would like to ask for a base of {target:,.0f}." if target else
           "I would like to ask for " + _slot("your number") + ".") + " " + _slot("one or two true reasons from your record"), "",
          "If we can agree on this, I am ready to " + _slot("accept / move forward") + ".", "",
          "Best regards,", "", "---",
          "Say it in your own words. Send it yourself; Callback never accepts, declines or negotiates for you."]
    return "\n".join(L) + "\n"


# ---------------------------------------------------------------- network and referral asks

def network_list(prof: Profile, pack: dict | None = None) -> str:
    """People and places that hire in this field: from the pack's channels plus the person's own references."""
    lines = ["# Network list", ""]
    ch = (pack or {}).get("channels") or {}
    if isinstance(ch, list):
        lines += ["## Where people in this field find work", ""] + [f"- {x if isinstance(x, str) else x.get('name', x)}" for x in ch] + [""]
    elif isinstance(ch, dict):
        for k in ("agencies", "unions_and_dispatch", "events", "community_and_nonprofit_boards", "schools_and_apprenticeship"):
            v = ch.get(k)
            if v:
                lines += [f"## {k.replace('_', ' ').capitalize()}", ""] + [f"- {x if isinstance(x, str) else x.get('name', x)}" for x in v] + [""]
    refs = prof.answers.get("references") or []
    named = [r for r in refs if isinstance(r, dict) and r.get("name")] if isinstance(refs, list) else []
    if named:
        lines += ["## People who know your work (ask before naming them)", ""]
        lines += [f"- {r.get('name')}: {r.get('relationship') or ''}" for r in named]
        lines.append("")
    if prof.record.jobs:
        lines += ["## Former coworkers", ""]
    for j in prof.record.jobs:
        lines.append(f"- Former coworkers at {j.employer}: who moved to employers you want?")
    return "\n".join(lines) + "\n"


NETWORK_COLUMNS = ["id", "name", "relationship", "company", "role_id", "ask_kind", "status", "asked_at", "follow_up_at",
                   "reply_at", "notes"]
ASK_KINDS = ("referral", "intro", "info_chat", "reference", "recruiter", "agency", "union")
ASK_STATUSES = ("to_ask", "drafted", "asked", "agreed", "referred", "declined", "no_reply", "thanked")


class NetworkTracker:
    """me/network.csv: who you asked, for what, and what happened. Names stay in me/ (gitignored)."""

    def __init__(self, path: Path | None = None):
        self.path = Path(path) if path else paths.me("network.csv")

    def rows(self) -> list[dict]:
        if not self.path.is_file():
            return []
        with self.path.open(newline="", encoding="utf-8") as f:
            return [dict(r) for r in csv.DictReader(f)]

    def _write(self, rows: list[dict]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=NETWORK_COLUMNS, extrasaction="ignore")
            w.writeheader()
            for r in rows:
                w.writerow({c: r.get(c, "") for c in NETWORK_COLUMNS})

    def add(self, name: str, ask_kind: str = "referral", company: str = "", relationship: str = "", role_id: str = "",
            notes: str = "") -> dict:
        if ask_kind not in ASK_KINDS:
            raise ValueError(f"unknown ask {ask_kind!r}; use one of {', '.join(ASK_KINDS)}")
        rows = self.rows()
        for r in rows:  # same person, same company, same ask: one row
            if (r["name"].lower(), r["company"].lower(), r["ask_kind"]) == (name.lower(), company.lower(), ask_kind):
                return r
        r = {"id": str(max([int(x["id"]) for x in rows if x.get("id", "").isdigit()] + [0]) + 1), "name": name,
             "relationship": relationship, "company": company, "role_id": role_id, "ask_kind": ask_kind,
             "status": "to_ask", "notes": notes}
        rows.append(r)
        self._write(rows)
        return r

    def update(self, nid: str, today: date | None = None, follow_days: int = 5, **changes) -> dict:
        today = today or date.today()
        if "status" in changes and changes["status"] not in ASK_STATUSES:
            raise ValueError(f"unknown status {changes['status']!r}; use one of {', '.join(ASK_STATUSES)}")
        rows = self.rows()
        for r in rows:
            if r["id"] == str(nid):
                if changes.get("status") == "asked" and not r.get("asked_at"):
                    r["asked_at"] = today.isoformat()
                    r["follow_up_at"] = (today + timedelta(days=follow_days)).isoformat()
                if changes.get("status") in ("agreed", "referred", "declined") and not r.get("reply_at"):
                    r["reply_at"] = today.isoformat()
                r.update({k: str(v) for k, v in changes.items() if k in NETWORK_COLUMNS})
                self._write(rows)
                return r
        raise KeyError(f"no network row with id {nid}")

    def due(self, today: date | None = None) -> list[dict]:
        t = (today or date.today()).isoformat()
        return [r for r in self.rows() if r.get("status") == "asked" and r.get("follow_up_at") and r["follow_up_at"] <= t]

    def summary(self, today: date | None = None) -> str:
        rows = self.rows()
        if not rows:
            return "No referral or intro asks tracked yet."
        c = Counter(r.get("status") for r in rows)
        parts = [f"{c[s]} {s.replace('_', ' ')}" for s in ASK_STATUSES if c[s]]
        due = self.due(today)
        return f"Asks: {', '.join(parts)}." + (f" {len(due)} to nudge: {', '.join(r['name'] for r in due)}." if due else "")


def referral_ask_scaffold(person: dict, row: dict | None = None, answers: dict | None = None) -> str:
    """A referral or intro ask skeleton for one person. The person writes the personal lines and sends it."""
    row = row or {}
    kind = person.get("ask_kind") or "referral"
    role = f"the {row.get('title')} role" if row.get("title") else _slot("the role or kind of work")
    where = row.get("company") or person.get("company") or _slot("the employer")
    ask = {"referral": f"Would you be open to referring me for {role} at {where}? I can send my resume and the posting link.",
           "intro": f"Would you be open to introducing me to someone at {where} who knows about {role}?",
           "info_chat": f"Could I ask you a few questions about working at {where}? Fifteen minutes by phone, at a time that suits you.",
           "reference": "Would you be willing to be a reference for me? I would tell you before anyone calls.",
           }.get(kind, f"Could you point me to the right person at {where} about {role}?")
    name = (person.get("name") or "").split()[0] if person.get("name") else ""
    return "\n\n".join([f"Hi {name}," if name else "Hi,", _slot("a personal opening: how you know them, how they are"),
                        f"I am applying for {role} at {where}." if kind in ("referral", "intro") else "", ask,
                        "No pressure at all if it is not a good time.", "Thank you,", "---",
                        "Send it yourself. Then mark it asked: Callback sets a follow-up in 5 days."]).replace("\n\n\n\n", "\n\n") + "\n"


# ---------------------------------------------------------------- measuring

def _day(s: str) -> date | None:
    try:
        return datetime.fromisoformat(str(s).replace("Z", "+00:00")[:19]).date()
    except ValueError:
        try:
            return datetime.strptime(str(s)[:10], "%Y-%m-%d").date()
        except ValueError:
            return None


def business_days(a: date, b: date) -> int:
    if b <= a:
        return 0
    n, d = 0, a
    while d < b:
        d += timedelta(days=1)
        n += d.weekday() < 5
    return n


POSITIVE = ("interview", "assessment", "offer", "screen", "call")


def replied(r: dict) -> bool:
    return bool(r.get("reply_at") or r.get("reply_kind")) or r.get("status") in ("replied", "interview", "offer", "accepted", "rejected")


def positive(r: dict) -> bool:
    k = (r.get("reply_kind") or "").lower()
    return r.get("status") in ("interview", "offer", "accepted") or any(p in k for p in POSITIVE)


def sent_rows(rows: list[dict]) -> list[dict]:
    return [r for r in rows if r.get("submitted_at") and _day(r["submitted_at"])
            and r.get("status") not in ("found", "shortlisted", "packed", "filled", "ready", "needs_you", "skipped")]


def steer(n: int, rate: float | None, base: float | None, min_n: int = 20) -> str:
    if n < min_n:
        return f"too early (n={n}, needs {min_n})"
    if not base:
        return "hold (no replies yet anywhere to compare)"
    if rate >= 1.5 * base:
        return "grow"
    if rate <= 0.5 * base:
        return "cut"
    return "hold"


REPLY_EVENT = re.compile(r"reply|interview|reject|offer|screen|assessment", re.I)
ROUTE_WORDS = (("email", r"mailto:|\bemail"), ("phone", r"tel:|\bphone|\bcall\b"), ("walk_in", r"walk.?in|in person"),
               ("agency", r"agency|recruiter"), ("paper", r"paper|mail(ed)? in|\.pdf\b"))
DIMS = (("family", "role family"), ("resume_variant", "resume variant"), ("route", "route"), ("source", "source"),
        ("lane", "lane"), ("tier", "tier"), ("ats", "job system"), ("age", "days since sent"))


def route_of(r: dict) -> str:
    """How the application went in: online, email, phone, walk_in, agency or paper (from the tracker row)."""
    via = f"{r.get('submitted_via') or ''} {r.get('apply_route') or ''}".strip().lower()
    for name, rx in ROUTE_WORDS:
        if re.search(rx, via):
            return name
    return "online" if via or r.get("url") else ""


def age_bucket(bd: int) -> str:
    return "0-4 business days" if bd < 5 else "5-9" if bd < 10 else "10-19" if bd < 20 else "20+"


def with_events(rows: list[dict], events: list[dict] | None) -> list[dict]:
    """Rows with reply_kind / reply_at filled from the event log when the row itself has none."""
    by_app: dict[str, list] = defaultdict(list)
    for e in events or []:
        if REPLY_EVENT.search(str(e.get("kind") or "")):
            by_app[str(e.get("application_id") or "")].append(e)
    out = []
    for r in rows:
        r = dict(r)
        ev = sorted(by_app.get(str(r.get("id") or ""), []), key=lambda e: str(e.get("at") or ""))
        if ev and not (r.get("reply_kind") or r.get("reply_at")):
            pos = [e for e in ev if any(p in str(e.get("kind") or "").lower() for p in POSITIVE)]
            e = (pos or ev)[0]
            r["reply_kind"], r["reply_at"] = str(e.get("kind") or "reply"), str(e.get("at") or "")[:10]
        out.append(r)
    return out


def _key(r: dict, dim: str, today: date) -> str:
    if dim == "route":
        v = route_of(r)
    elif dim == "age":
        v = age_bucket(business_days(_day(r["submitted_at"]), today))
    else:
        v = r.get(dim) or (r.get("tier") if dim == "family" else "")
    return str(v or "(not set)")


def reply_rates(rows: list[dict], dim: str = "family", today: date | None = None, mature_days: int = 10,
                min_n: int = 20) -> dict:
    """Reply and interview rate per bucket of `dim`, on matured applications only (sent at least `mature_days`
    business days ago). A bucket gets a grow / cut / hold call only at matured n >= min_n."""
    today = today or date.today()
    sent = sent_rows(rows)
    mat = [r for r in sent if business_days(_day(r["submitted_at"]), today) >= mature_days]
    base = sum(replied(r) for r in mat) / len(mat) if mat else None
    g: dict[str, list] = defaultdict(list)
    for r in sent:
        g[_key(r, dim, today)].append(r)
    buckets = []
    for k, items in g.items():
        m = [r for r in items if r in mat]
        rep, pos = sum(replied(r) for r in m), sum(positive(r) for r in m)
        rate = rep / len(m) if m else None
        buckets.append({"bucket": k, "sent": len(items), "matured": len(m), "replies": rep, "positive": pos,
                        "rate": rate, "interview_rate": pos / len(m) if m else None,
                        "replies_so_far": sum(replied(r) for r in items), "mature_enough": len(m) >= min_n,
                        "steer": steer(len(m), rate, base, min_n)})
    buckets.sort(key=lambda b: (-b["matured"], -b["sent"], b["bucket"]))
    return {"dim": dim, "sent": len(sent), "matured": len(mat), "rate": base,
            "positive": sum(positive(r) for r in mat), "buckets": buckets, "mature_days": mature_days, "min_n": min_n}


def measure_data(rows: list[dict], events: list[dict] | None = None, mature_days: int = 10, min_n: int = 20,
                 today: date | None = None) -> dict:
    """Every dimension at once, plus the grow / cut / hold / too-early lists. Dimensions with nothing set are left out."""
    today = today or date.today()
    rows = with_events(rows, events)
    first = reply_rates(rows, "family", today, mature_days, min_n)
    sent = sent_rows(rows)
    dims = {}
    for dim, _ in DIMS:
        res = first if dim == "family" else reply_rates(rows, dim, today, mature_days, min_n)
        if res["buckets"] and not (len(res["buckets"]) == 1 and res["buckets"][0]["bucket"] == "(not set)"):
            dims[dim] = res
    calls: dict[str, list] = {"grow": [], "cut": [], "hold": [], "too early": []}
    for dim, label in DIMS:
        if dim == "age" or dim not in dims:
            continue
        for b in dims[dim]["buckets"]:
            word = b["steer"].split(" ")[0] if b["mature_enough"] else "too early"
            calls.setdefault(word, []).append(f"{label}: {b['bucket']}" + ("" if b["mature_enough"] else f" (n={b['matured']})"))
    return {"today": today.isoformat(), "sent": len(sent), "matured": first["matured"], "replies": sum(replied(r) for r in sent
            if business_days(_day(r["submitted_at"]), today) >= mature_days), "positive": first["positive"],
            "rate": first["rate"], "interview_rate": (first["positive"] / first["matured"]) if first["matured"] else None,
            "replies_so_far": sum(replied(r) for r in sent), "verified": sum(1 for r in sent if r.get("verified") == "yes"),
            "mature_days": mature_days, "min_n": min_n, "dims": dims, "calls": calls}


def _pct(x) -> str:
    return "-" if x is None else f"{x:.0%}"


def measure(rows: list[dict], events: list[dict] | None = None, mature_days: int = 10, min_n: int = 20,
            today: date | None = None) -> str:
    """Reply and interview rates by role family, resume variant, route, source, lane, tier, job system and age,
    on matured applications only, with grow / cut calls only where a group has enough data."""
    d = measure_data(rows, events, mature_days, min_n, today)
    if not d["matured"]:
        return (f"Nothing to measure yet: applications need {mature_days} business days before reply rates mean anything"
                f" ({d['sent']} sent so far, {d['replies_so_far']} replies already).")
    out = [f"Matured: {d['matured']} of {d['sent']} sent (at least {mature_days} business days old). "
           f"Reply rate: {_pct(d['rate'])}. Interviews: {d['positive']} ({_pct(d['interview_rate'])}). "
           f"Verified with proof: {d['verified']} of {d['sent']}.", ""]
    if d["verified"] < d["sent"]:
        out += [f"Note: {d['sent'] - d['verified']} sent without proof (no confirmation page or email); they count as sent.", ""]
    for dim, label in DIMS:
        res = d["dims"].get(dim)
        if not res:
            continue
        out += [f"## By {label}", "", "| Group | Sent | Matured | Replies | Rate | Interviews | Call |", "|---|---|---|---|---|---|---|"]
        out += [f"| {b['bucket']} | {b['sent']} | {b['matured']} | {b['replies']} | {_pct(b['rate'])} | {b['positive']} | "
                f"{b['steer']} |" for b in res["buckets"]]
        out.append("")
    c = d["calls"]
    out += ["## What to change", ""]
    if not (c["grow"] or c["cut"] or c["hold"]):
        out.append(f"Too early to steer: no group has {min_n} matured applications yet. Keep the mix and look again next week.")
    else:
        out += [f"- Grow: {'; '.join(c['grow']) or 'none yet'}", f"- Cut: {'; '.join(c['cut']) or 'none yet'}"]
        if c["hold"]:
            out.append(f"- Hold: {'; '.join(c['hold'])}")
        out.append("Change one thing at a time, so the next reading says what worked.")
    if c["too early"]:
        out.append(f"- Too early (under {min_n} matured): " + "; ".join(c["too early"][:12]) + (" ..." if len(c["too early"]) > 12 else ""))
    if d["matured"] < min_n:
        out += ["", f"Small sample: {d['matured']} matured applications in all. Treat every rate above as a hint, not a decision."]
    return "\n".join(out).rstrip() + "\n"


def measure_line(rows: list[dict], events: list[dict] | None = None, mature_days: int = 10, min_n: int = 20,
                 today: date | None = None) -> str:
    """One line for /status and the digest."""
    d = measure_data(rows, events, mature_days, min_n, today)
    if not d["sent"]:
        return ""
    if not d["matured"]:
        return f"Replies: {d['replies_so_far']} so far on {d['sent']} sent; rates show once applications are {mature_days} business days old."
    line = (f"Replies: {d['replies']} of {d['matured']} matured ({_pct(d['rate'])}), interviews {d['positive']} "
            f"({_pct(d['interview_rate'])}).")
    c = d["calls"]
    if c["grow"] or c["cut"]:
        line += " " + " ".join(x for x in (f"Grow: {c['grow'][0]}." if c["grow"] else "", f"Cut: {c['cut'][0]}." if c["cut"] else "") if x)
    else:
        line += f" Too early to steer (a group needs {min_n} matured)."
    return line + " Details: python3 -m callback measure"


# ---------------------------------------------------------------- pace

def week_start(d: date) -> date:
    return d - timedelta(days=d.weekday())


def weekly_counts(rows: list[dict], today: date | None = None, weeks: int = 8) -> list[dict]:
    """Sent, verified and replies per week (Monday start), oldest first."""
    today = today or date.today()
    start = week_start(today) - timedelta(weeks=weeks - 1)
    out = [{"week": (start + timedelta(weeks=i)).isoformat(), "sent": 0, "verified": 0, "replies": 0} for i in range(weeks)]
    idx = {w["week"]: w for w in out}
    for r in sent_rows(rows):
        w = idx.get(week_start(_day(r["submitted_at"])).isoformat())
        if w:
            w["sent"] += 1
            w["verified"] += r.get("verified") == "yes"
    for r in rows:
        d = _day(r.get("reply_at") or "")
        w = idx.get(week_start(d).isoformat()) if d else None
        if w:
            w["replies"] += 1
    return out


def weekly_goal(answers: dict) -> int:
    return int(_num((answers.get("goal") or {}).get("applications_per_week")) or 5)


def pace(rows: list[dict], answers: dict, today: date | None = None) -> str:
    today = today or date.today()
    target = weekly_goal(answers)
    weeks = weekly_counts(rows, today, 4)
    done = weeks[-1]["sent"]
    left = max(0, target - done)
    days_left = 7 - today.weekday()
    easy = max(1, target // 2)
    g = _guidance(answers)
    line = (f"This week: {done} of {target} sent. {left} to go in {days_left} day(s)"
            f"{f', about {-(-left // days_left)} a day' if left else ''}.")
    if g == "just_do_it":
        return line + "\n"
    trend = " ".join(f"{w['sent']}" for w in weeks)
    avg = sum(w["sent"] for w in weeks[:-1]) / 3
    interviews = sum(1 for r in rows if r.get("status") == "interview")
    out = [line, f"Last 4 weeks (oldest first): {trend}. Average before this week: {avg:.1f}.",
           f"Replies this week: {weeks[-1]['replies']}. Interviews open: {interviews}."]
    if avg and avg < target * 0.6:
        out.append(f"You are below your target most weeks. Lower it to {max(1, round(avg))}, or keep it and use the easy week below.")
    out.append(f"Easy-week option: aim for {easy} and spend the rest on one interview prep or one referral ask.")
    if g == "step_by_step":
        out.append("Next step: run /daily to see today's roles, then make one pack.")
    return "\n".join(out) + "\n"


# ---------------------------------------------------------------- misc

def status_counts(rows: list[dict]) -> Counter:
    return Counter(r.get("status") or "found" for r in rows)


def load_pack(field_id) -> dict:
    """One profession pack id or a list of them (merged); `includes:` is followed. Same loader as profile.load_pack."""
    from .profile import load_pack as _load, merge_packs
    ids = field_id if isinstance(field_id, list) else [field_id]
    return merge_packs([_load(i) for i in ids if i])
