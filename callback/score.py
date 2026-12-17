"""Score roles 0-10 from policy.yaml, falling back to what the person said in onboarding.

score_job(job, pol) -> (score 0-10 or -1 when dropped, reasons, lane)
effective_policy(policy, search, answers, record) fills blank scoring settings from their own
answers: title families from search.yaml, places from answers.places, the pay floor from
answers.pay, skills from the record. Skipped items (needs_you) are never turned into filters.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from functools import lru_cache

from .sources.base import norm_country


def n(v) -> float:
    """Points from policy.yaml; blank means 0."""
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


@lru_cache(maxsize=1024)
def rx(pattern: str) -> re.Pattern:
    return re.compile(pattern, re.I)


def _words_re(phrases: list[str]) -> str:
    parts = []
    for p in phrases:
        toks = [re.escape(t) for t in re.split(r"\s+", (p or "").strip().lower()) if t]
        if toks:
            parts.append(r"\b" + r"\W+(?:\w+\W+){0,2}?".join(toks) + r"\b")
    return "|".join(parts)


def age_hours(posted: str | None, now: datetime | None = None) -> float | None:
    if not posted:
        return None
    now = now or datetime.now(timezone.utc)
    try:
        dt = datetime.fromisoformat(str(posted).replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return max(0.0, (now - dt).total_seconds() / 3600)


PAY_RE = re.compile(r"(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)\s*(k)?", re.I)


def parse_pay(text: str | None) -> tuple[float | None, str | None, str]:
    """(highest stated amount as yearly, currency, 'hour'|'year'|'') from a pay string."""
    t = str(text or "")
    if not t:
        return None, None, ""
    nums = []
    for m in PAY_RE.finditer(t):
        v = float(m.group(1).replace(",", ""))
        if m.group(2):
            v *= 1000
        if v >= 7:
            nums.append(v)
    if not nums:
        return None, None, ""
    v = max(nums)
    unit = "hour" if re.search(r"hour|/hr|hourly|per h\b", t, re.I) or v < 300 else "year"
    yearly = v * 2080 if unit == "hour" else v
    cur = None
    for code, pat in (("USD", r"\busd\b|us\$"), ("CAD", r"\bcad\b|ca\$|c\$"), ("GBP", r"£|\bgbp\b"),
                      ("AUD", r"\baud\b|a\$"), ("EUR", r"€|\beur\b")):
        if re.search(pat, t, re.I):
            cur = code
            break
    return yearly, cur, unit


def effective_policy(policy: dict, search: dict | None = None, answers: dict | None = None,
                     record_skills: list[str] | None = None) -> dict:
    pol = {k: (dict(v) if isinstance(v, dict) else v) for k, v in (policy or {}).items()}
    sc = dict(pol.get("scoring") or {})
    search, answers = search or {}, answers or {}
    # template rows with blank values count as not set
    sc["title_families"] = [f for f in sc.get("title_families") or [] if isinstance(f, dict) and f.get("re")]
    sc["lanes"] = [l for l in sc.get("lanes") or [] if isinstance(l, dict) and (l.get("re") or l.get("remote"))]
    if not any(n((r or {}).get("pts")) for r in sc.get("recency") or []):
        sc["recency"] = []
    sc["must_have_skills"] = {k: v for k, v in (sc.get("must_have_skills") or {}).items() if k and n(v)}
    goal = answers.get("goal") or {}
    types = [str(t).lower().replace("-", "_").replace(" ", "_") for t in (goal.get("employment_types") or [])
             if t] if isinstance(goal.get("employment_types"), list) else []
    if types and "employment_types" not in pol:
        pol["employment_types"] = types
    if "home_region" not in pol:
        ident = answers.get("identity") or {}
        addrs = ident.get("addresses") if isinstance(ident.get("addresses"), list) else []
        reg = next((a.get("region") for a in addrs if isinstance(a, dict) and a.get("region")), None)
        if not reg:
            m = re.search(r",\s*([A-Z]{2})\b", " ".join(map(str, (answers.get("places") or {}).get("regions_cities") or [])))
            reg = m.group(1) if m else None
        pol["home_region"] = str(reg).upper() if reg else None
    if not sc.get("title_families"):
        fams = []
        for f in search.get("families") or []:
            titles = [t for t in (f or {}).get("titles") or [] if t]
            if titles:
                fams.append({"name": f.get("name") or titles[0], "re": _words_re(titles), "pts": 10})
        if not fams:
            tw = ((answers.get("goal") or {}).get("target_work")) or ""
            words = [w for w in re.split(r"[^a-z]+", tw.lower()) if len(w) > 3 and w not in ("ideally", "work", "with", "jobs", "role", "roles")]
            if words:
                fams.append({"name": "target work", "re": "|".join(rf"\b{re.escape(w)}" for w in words[:6]), "pts": 6})
        sc["title_families"] = fams
    if not sc.get("lanes"):
        places = answers.get("places") or {}
        lanes = []
        countries = [norm_country(c) or c for c in places.get("countries") or []]
        cities = places.get("regions_cities") or places.get("cities") or []
        modes = [m.lower() for m in places.get("modes") or []]
        if isinstance(cities, str):
            cities = [cities]
        for c in cities:
            core = re.sub(r"\b(metro|area|region|greater)\b", "", str(c), flags=re.I).strip()
            if core:
                lanes.append({"name": f"{core} on-site or hybrid", "re": rf"\b{re.escape(core)}\b",
                              "country": countries[0] if countries else None, "pts": 3})
        if "remote" in modes:
            for cc in countries or [None]:
                lanes.append({"name": f"remote {cc or ''}".strip(), "remote": True, "country": cc, "pts": 3})
        sc["lanes"] = lanes
    if not sc.get("must_have_skills") and record_skills:
        sc["must_have_skills"] = {s: 1 for s in record_skills[:25]}
        sc.setdefault("skill_cap", 3)
    if not sc.get("recency"):
        sc["recency"] = [{"max_hours": 72, "pts": 2}, {"max_hours": 168, "pts": 1}, {"min_hours": 720, "pts": -2}]
    pay = sc.get("pay") or {}
    if not pay.get("floor"):
        for b in ((answers.get("pay") or {}).get("by_region") or []):
            if b.get("floor"):
                yearly = float(b["floor"]) * (2080 if str(b.get("unit", "")).startswith("hour") else 1)
                pay = {"floor": yearly, "currency": b.get("currency"), "below_floor": pay.get("below_floor", "drop")}
                break
    sc["pay"] = pay
    sc.setdefault("off_lane", "drop" if sc.get("lanes") else "keep")
    pol["scoring"] = sc
    return pol


def pick_lane(job: dict, lanes: list[dict]) -> dict | None:
    loc = str(job.get("location") or "")
    remote = bool(job.get("remote")) or bool(re.search(r"\bremote\b", loc, re.I))
    jc = norm_country(job.get("country"))
    for lane in lanes:
        if lane.get("remote"):
            if not remote:
                continue
            want = lane.get("country")
            if not want or not jc or jc == want or re.search(rf"\b{re.escape(str(want))}\b", loc, re.I):
                if want and jc and jc != want:
                    continue
                return lane
            continue
        if lane.get("re") and rx(lane["re"]).search(loc):
            return lane
    return None


def max_points(sc: dict) -> float:
    title = max([n(f.get("pts")) for f in sc.get("title_families") or []] + [n((sc.get("adjacent_title") or {}).get("pts")), 0])
    lane = max([n(l.get("pts")) for l in sc.get("lanes") or []] + [0])
    rec = max([n(r.get("pts")) for r in sc.get("recency") or []] + [0])
    total_sk = sum(n(v) for v in (sc.get("must_have_skills") or {}).values())
    skills = min(n(sc.get("skill_cap")) or total_sk, total_sk)
    sched = n((sc.get("schedule_fit") or {}).get("pts"))
    return max(1.0, title + lane + rec + skills + sched)


US_STATES = ("AL AK AZ AR CA CO CT DE FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH OK "
             "OR PA RI SC SD TN TX UT VT VA WA WV WI WY DC").split()
NON_FULL = r"\b(contract(or)?|1099|freelance|part[- ]time|temporary|temp\b|per[- ]diem|independent contractor|gig|commission[- ]only)\b"


def wrong_type(job: dict, pol: dict) -> str | None:
    """Person wants full-time only and the title (or a clear line in the posting) says otherwise."""
    types = pol.get("employment_types") or []
    if not types or set(types) - {"full_time", "permanent"}:
        return None
    title = str(job.get("title") or "")
    desc = str(job.get("description") or "")[:3000]
    if re.search(NON_FULL, title, re.I):
        return "not full-time (you want full-time only)"
    m = re.search(r"(employment|job|position|contract)\s*type\s*:?\s*(contract(or)?|part[- ]time|temporary|freelance|1099)", desc, re.I) \
        or re.search(r"\b(independent contractor|1099 contractor|this is a contract(or)? (role|position))\b", desc, re.I)
    if m and not re.search(r"\bfull[- ]time\b", title, re.I):
        return "not full-time (you want full-time only)"
    return None


def state_limited(job: dict, pol: dict) -> str | None:
    """Remote US roles open only to some states, when the person's state is not one of them."""
    home = pol.get("home_region")
    if not home or home not in US_STATES:
        return None
    text = f"{job.get('title') or ''} | {job.get('location') or ''}"
    for grp in re.findall(r"\(([^)]*)\)", text) + [str(job.get("location") or "")]:
        codes = re.findall(r"\b([A-Z]{2})\b", grp)
        codes = [c for c in codes if c in US_STATES]
        rest = re.sub(r"\b[A-Z]{2}\b|remote|us|usa|united states|only|,|/|&|and|or|-|\s", "", grp, flags=re.I)
        if len(codes) >= 2 and not rest and home not in codes:
            return f"remote only for {', '.join(codes)}; you are in {home}"
    return None


def blocked(job: dict, pol: dict) -> str | None:
    bl = pol.get("blocklist") or {}
    comp = (job.get("company") or "").lower()
    for e in bl.get("employers") or []:
        if e and str(e).lower() in comp:
            return f"on your do-not-apply list ({e})"
    for pat in bl.get("title_patterns") or []:
        if pat and rx(str(pat)).search(job.get("title") or ""):
            return f"role kind you skip ({pat})"
    blob = f"{job.get('title', '')} {job.get('description', '')}".lower()
    for ind in (bl.get("industries") or []) + (bl.get("role_kinds") or []):
        if ind and re.search(rf"\b{re.escape(str(ind).lower())}\b", blob):
            return f"industry or role kind you avoid ({ind})"
    for u in bl.get("url_patterns") or []:
        if u and u in (job.get("url") or ""):
            return "source you blocked"
    return None


def score_job(job: dict, pol: dict, now: datetime | None = None) -> tuple[float, list[str], str | None]:
    sc = pol.get("scoring") or {}
    title = str(job.get("title") or "").strip()
    if not title:
        return -1, ["no title"], None
    why = blocked(job, pol) or wrong_type(job, pol) or state_limited(job, pol)
    if why:
        return -1, [why], None
    reasons: list[str] = []
    raw = 0.0
    tp = 0
    for fam in sc.get("title_families") or []:
        if fam.get("re") and rx(fam["re"]).search(title):
            tp = n(fam.get("pts"))
            reasons.append(f"title fits {fam.get('name')}")
            break
    if not tp:
        adj = sc.get("adjacent_title") or {}
        if adj.get("re") and rx(adj["re"]).search(title):
            tp = n(adj.get("pts"))
            reasons.append("nearby title")
        elif sc.get("title_families"):
            return -1, ["title outside your families"], None
    raw += tp
    lvl = sc.get("level") or {}
    for k, label in (("over_level", "above your level"), ("under_level", "below your level")):
        r = lvl.get(k) or {}
        if r.get("re") and rx(r["re"]).search(title):
            raw += n(r.get("pts"))
            reasons.append(label)
    desc = str(job.get("description") or "")
    yrs = [int(m) for m in re.findall(r"\b(\d{1,2})\+?\s*(?:-|to)?\s*(?:\d{1,2}\s*)?\+?\s*years?\s+(?:of\s+)?(?:\w+\s+){0,3}experience", desc.lower()) if int(m) <= 25]
    have = (sc.get("years") or {}).get("have")
    if yrs and have:
        need = min(yrs)
        if need > float(have):
            pen = (n((sc.get("years") or {}).get("over_ask_penalty_per_year")) or 1) * (need - float(have))
            raw -= pen
            reasons.append(f"asks {need}+ years, you have {have}")
    lane = pick_lane(job, sc.get("lanes") or [])
    if lane is None and sc.get("lanes"):
        if sc.get("off_lane", "drop") == "drop":
            return -1, ["outside your places"], None
        reasons.append("outside your places")
    elif lane:
        raw += n(lane.get("pts"))
        reasons.append(lane.get("name", "in your places"))
    blob = f"{title} {desc}".lower()
    hits, sk = [], 0.0
    for skill, pts in (sc.get("must_have_skills") or {}).items():
        if re.search(r"(?<![a-z0-9])" + re.escape(str(skill).lower()) + r"(?![a-z0-9])", blob):
            sk += n(pts)
            hits.append(str(skill))
    cap = float(sc.get("skill_cap") or sk or 0)
    sk = min(cap, sk) if cap else sk
    if sk:
        raw += sk
        reasons.append("uses your " + ", ".join(hits[:4]))
    age = age_hours(job.get("posted_at"), now)
    if age is not None:
        for r in sc.get("recency") or []:
            if "max_hours" in r and age <= r["max_hours"]:
                raw += n(r.get("pts"))
                reasons.append(f"posted {int(age // 24)}d ago")
                break
            if "min_hours" in r and age >= r["min_hours"]:
                raw += n(r.get("pts"))
                reasons.append(f"old posting ({int(age // 24)}d)")
                break
    pay = sc.get("pay") or {}
    yearly, cur, _ = parse_pay(job.get("pay"))
    if yearly and pay.get("floor"):
        same = not cur or not pay.get("currency") or cur == pay.get("currency")
        if same and yearly < float(pay["floor"]):
            if pay.get("below_floor", "drop") == "drop":
                return -1, [f"pay below your floor ({job.get('pay')})"], None
            raw -= 2
            reasons.append("pay below your floor")
        elif same:
            reasons.append("pay at or above your floor")
    for db in pol.get("deal_breakers") or []:
        if isinstance(db, dict) and db.get("re") and rx(db["re"]).search(blob):
            return -1, [f"deal breaker: {db.get('name') or db['re']}"], None
    score = round(max(0.0, min(10.0, 10 * raw / max_points(sc))), 1)
    return score, reasons, (lane or {}).get("name")


def score_all(jobs: list[dict], pol: dict, now: datetime | None = None) -> tuple[list[dict], list[dict]]:
    kept, dropped = [], []
    for j in jobs:
        s, reasons, lane = score_job(j, pol, now)
        row = {**j, "fit_score": s, "fit_reasons": reasons, "lane": lane}
        (dropped if s < 0 else kept).append(row)
    kept.sort(key=lambda r: r.get("posted_at") or "", reverse=True)
    kept.sort(key=lambda r: -r["fit_score"])
    return kept, dropped
