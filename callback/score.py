"""Score roles 0-10 from policy.yaml and the profession pack, falling back to what the person said.

score_job(job, pol) -> (score 0-10 or -1 when dropped, reasons, lane)
effective_policy(policy, search, answers, record_skills, pack=None, credentials=None) fills blank
scoring settings from the person's own answers (title families from search.yaml, places, pay floor,
skills from the record) and then from the profession pack (title families at lower points, excluded
titles, level signals, keyword weights, licences). The person's words always come first. Skipped
items (needs_you) are never turned into filters.

What a score is made of (each part is optional and set in policy.yaml `scoring:`):
  title: exact, close or stretch match with the person's own titles (callback/titles.py), or the regular
  expressions in policy.yaml title_families when they wrote some; no match drops the role,
  level (under/over/boost from the person's level and the pack's level signals), years asked vs
  years held (sweet spot bonus, penalty per year over, drop when far over), geography lane,
  keywords and tickets the person has, recency, ATS ease, schedule and physical fit, licences the
  posting requires that the person lacks, pay floor (per currency, hourly or yearly).
Hard drops: blocklist, hard-excluded titles, wrong employment type, state-limited remote roles,
off-lane places, pay under the floor, deal breakers.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from functools import lru_cache

from . import pay as pay_words, titles, where
from .sources.base import norm_country


def n(v) -> float:
    """Points from policy.yaml; blank means 0."""
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


@lru_cache(maxsize=2048)
def rx(pattern: str) -> re.Pattern:
    return re.compile(pattern, re.I)


def _ok_re(pattern) -> bool:
    if not pattern or not isinstance(pattern, str):
        return False
    try:
        rx(pattern)
        return True
    except re.error:
        return False


def _words_re(phrases: list[str]) -> str:
    """Regex that matches each phrase as words, allowing up to two words between its tokens."""
    parts = []
    for p in phrases:
        toks = [re.escape(t) for t in re.split(r"\s+", str(p or "").strip().lower()) if t]
        if toks:
            parts.append(r"\b" + r"\W+(?:\w+\W+){0,2}?".join(toks) + r"\b")
    return "|".join(parts)


def _phrases_re(phrases: list[str]) -> str:
    """Regex that matches each phrase exactly as written (word bounded)."""
    parts = [r"\b" + r"\W+".join(re.escape(t) for t in str(p).lower().split()) + r"\b" for p in phrases if str(p or "").strip()]
    return "|".join(parts)


REL_RE = re.compile(r"(\d+)\+?\s*(minute|hour|day|week|month)s?\s+ago|^(today|just posted|new)$|^yesterday$", re.I)


def age_hours(posted, now: datetime | None = None) -> float | None:
    """Hours since posting. Accepts ISO dates, '2026-12-01', 'December 3, 2026', '3 days ago', 'Just posted'."""
    if posted in (None, ""):
        return None
    now = now or datetime.now(timezone.utc)
    s = str(posted).strip()
    m = REL_RE.search(s)
    if m:
        if m.group(3):
            return 0.0
        if s.lower() == "yesterday":
            return 24.0
        mult = {"minute": 1 / 60, "hour": 1, "day": 24, "week": 168, "month": 720}[m.group(2).lower()]
        return float(m.group(1)) * mult
    dt = None
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        for fmt in ("%Y-%m-%d", "%B %d, %Y", "%b %d, %Y", "%d %B %Y", "%d %b %Y", "%m/%d/%Y"):
            try:
                dt = datetime.strptime(s[:20].strip(), fmt)
                break
            except ValueError:
                continue
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return max(0.0, (now - dt).total_seconds() / 3600)


PAY_RE = re.compile(r"(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)\s*(k)?", re.I)
HOURS_PER_YEAR = 2080


def parse_pay(text) -> tuple[float | None, str | None, str]:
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
    unit = "hour" if re.search(r"hour|/hr|hourly|per h\b|an hr", t, re.I) or v < 300 else "year"
    yearly = v * HOURS_PER_YEAR if unit == "hour" else v
    cur = None
    for code, pat in (("USD", r"\busd\b|us\$"), ("CAD", r"\bcad\b|ca\$|c\$"), ("GBP", r"£|\bgbp\b"),
                      ("AUD", r"\baud\b|a\$"), ("NZD", r"\bnzd\b|nz\$"), ("EUR", r"€|\beur\b")):
        if re.search(pat, t, re.I):
            cur = code
            break
    return yearly, cur, unit


def job_pay(job: dict) -> tuple[float | None, str | None, str]:
    """Pay from a job row: structured min/max fields first, then the pay text."""
    mx = job.get("pay_max") or job.get("max_amount") or job.get("pay_min") or job.get("min_amount")
    cur = job.get("currency") or None
    if mx not in (None, ""):
        try:
            v = float(mx)
            unit = str(job.get("pay_unit") or job.get("interval") or "")
            hourly = unit.startswith("hour") or (not unit and v < 300)
            return (v * HOURS_PER_YEAR if hourly else v), cur, ("hour" if hourly else "year")
        except (TypeError, ValueError):
            pass
    text = job.get("pay") or job.get("salary") or job.get("pay_range")
    if not text:
        m = PAY_LINE_RE.search(str(job.get("description") or ""))
        text = m.group(0) if m else ""
    return parse_pay(text)


# A pay line inside the posting text ("Pay rate: $22.00-$24.50 per hour"), used when the feed has no pay field.
PAY_LINE_RE = re.compile(r"(?:pay|wage|salary|compensation|rate)[^.\n$£€]{0,40}?[$£€]\s?\d[\d,.]*(?:\s*[kK])?"
                         r"(?:\s*(?:-|–|to)\s*[$£€]?\s?\d[\d,.]*(?:\s*[kK])?)?(?:\s*(?:per|an|a|/)\s*(?:hour|hr|year|yr|annum|week|month))?", re.I)
OVERNIGHT_RE = re.compile(r"\b(?:(?:[6-9]|1[01])(?::\d\d)?\s*p\.?m\.?|(?:2[0-3]):\d\d)\s*(?:-|–|to|until)\s*"
                          r"(?:(?:1[0-2]|[1-7])(?::\d\d)?\s*a\.?m\.?|0[0-7]:\d\d)", re.I)


COUNTRY_CURRENCY = {"US": "USD", "CA": "CAD", "GB": "GBP", "AU": "AUD", "NZ": "NZD", "IE": "EUR"}


def _yes(v) -> bool | None:
    if isinstance(v, bool):
        return v
    s = str(v or "").strip().lower()
    if s in ("yes", "y", "true", "ok", "fine"):
        return True
    if s in ("no", "n", "false", "never", "none"):
        return False
    first = re.split(r"[\s,.;:(]+", s, maxsplit=1)[0]  # "no overnights", "yes, with notice"
    if first in ("no", "never", "not"):
        return False
    if first in ("yes", "ok", "fine", "sure"):
        return True
    return None


def _num(v) -> float | None:
    m = re.search(r"\d+(?:\.\d+)?", str(v or ""))
    return float(m.group(0)) if m else None


# ---------------------------------------------------------------- policy assembly

def apply_pack(sc: dict, pack: dict, level: str | None = None, have_skills: list[str] | None = None,
               credentials: list[str] | None = None, own_titles: list[str] | None = None) -> dict:
    """Add a profession pack to scoring settings. The person's own families keep their points;
    pack families come in at pack_family_pts (default 7 of 10)."""
    if not pack:
        return sc
    sc = dict(sc)
    own = " ".join(own_titles or []).lower()
    fam_pts = n(sc.get("pack_family_pts")) or 7
    fams = list(sc.get("title_families") or [])
    names = {str(f.get("name")) for f in fams}
    for f in pack.get("title_families") or []:
        if not isinstance(f, dict) or f.get("name") in names:
            continue
        pat = f.get("re") if _ok_re(f.get("re")) else _words_re(f.get("titles") or [])
        if pat:
            fams.append({"name": f.get("name"), "re": pat, "pts": fam_pts, "from": "pack"})
    sc["title_families"] = fams
    ex = [e for e in pack.get("exclude_titles") or [] if e and str(e).lower() not in own]
    if ex:
        pat = _phrases_re(ex)
        sc["hard_exclude_title"] = "|".join(p for p in (sc.get("hard_exclude_title"), pat) if _ok_re(p))
    sig = pack.get("level_signals") or {}
    # blank template rows ({re: , pts: }) count as unset, so the pack's level words fill them
    lvl = {k: v for k, v in (sc.get("level") or {}).items()
           if not isinstance(v, dict) or _ok_re(v.get("re")) or "min" in v or isinstance(v, list)}
    lv = (level or "").lower()
    def sig_re(*keys):
        return _phrases_re([w for k in keys for w in sig.get(k) or []])
    if lv and sig:
        if lv.startswith(("entry", "first", "new", "junior", "student", "apprent")):
            lvl.setdefault("over_level", {"re": sig_re("lead"), "pts": -3})
            lvl.setdefault("boost", {"re": sig_re("entry"), "pts": 1})
        elif lv.startswith(("lead", "senior", "manag", "super")):
            lvl.setdefault("under_level", {"re": sig_re("entry"), "pts": -2})
            lvl.setdefault("boost", {"re": sig_re("lead"), "pts": 1})
        else:
            lvl.setdefault("boost", {"re": sig_re("experienced"), "pts": 1})
    sc["level"] = {k: v for k, v in lvl.items() if not isinstance(v, dict) or _ok_re(v.get("re")) or "min" in v}
    kw = dict(sc.get("must_have_skills") or {})
    have = " | ".join(s.lower() for s in (have_skills or []) + (credentials or []))
    for word, wt in (pack.get("keyword_weights") or {}).items():
        if word in kw:
            continue
        if not have or re.search(r"(?<![a-z0-9])" + re.escape(str(word).lower()) + r"(?![a-z0-9])", have):
            kw[word] = n(wt) or 1
    sc["must_have_skills"] = kw
    if kw and not sc.get("skill_cap"):
        sc["skill_cap"] = 4
    lic = list(sc.get("required_licences") or [])
    cred = " | ".join(c.lower() for c in credentials or [])
    for l in pack.get("licences") or []:
        if isinstance(l, dict) and _ok_re(l.get("re")):
            held = bool(cred) and bool(rx(l["re"]).search(cred))
            lic.append({"name": l.get("name"), "re": l["re"], "held": held})
    sc["required_licences"] = lic
    return sc


def effective_policy(policy: dict, search: dict | None = None, answers: dict | None = None,
                     record_skills: list[str] | None = None, pack: dict | None = None,
                     credentials: list[str] | None = None) -> dict:
    pol = {k: (dict(v) if isinstance(v, dict) else v) for k, v in (policy or {}).items()}
    sc = dict(pol.get("scoring") or {})
    search, answers = search or {}, answers or {}
    # template rows with blank values count as not set
    sc["title_families"] = [f for f in sc.get("title_families") or [] if isinstance(f, dict) and _ok_re(f.get("re"))]
    sc["lanes"] = [l for l in sc.get("lanes") or [] if isinstance(l, dict) and (_ok_re(l.get("re")) or l.get("remote"))]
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
    own_titles: list[str] = []
    if not sc.get("title_families"):
        mine = [f for f in search.get("families") or [] if (f or {}).get("titles") and (f or {}).get("tier", "core") == "core"]
        if not mine and goal.get("target_work"):
            from .sources.families import families_from_words
            mine = [f for f in families_from_words(goal["target_work"], pack) if f["tier"] == "core"]
        if mine:
            pol["match"] = {"families": mine, "pack": pack or {}, "level": goal.get("level")}
        fams = []
        for f in search.get("families") or []:
            titles = [t for t in (f or {}).get("titles") or [] if t]
            own_titles += titles
            if titles:
                from .sources.families import variants
                wide = list(dict.fromkeys(v for t in titles for v in variants(str(t))))  # lab <-> laboratory, aide <-> assistant
                fams.append({"name": f.get("name") or titles[0], "re": _words_re(wide), "pts": 10})
            ex = [e for e in (f or {}).get("exclude") or [] if e]
            if ex:
                sc["hard_exclude_title"] = "|".join(p for p in (sc.get("hard_exclude_title"), _phrases_re(ex)) if p)
        if not fams and not pack:
            tw = (goal.get("target_work")) or ""
            words = [w for w in re.split(r"[^a-z]+", tw.lower()) if len(w) > 3 and w not in ("ideally", "work", "with", "jobs", "role", "roles")]
            if words:
                fams.append({"name": "target work", "re": "|".join(rf"\b{re.escape(w)}" for w in words[:6]), "pts": 6})
        sc["title_families"] = fams
    if not sc.get("lanes"):
        places = answers.get("places") or {}
        lanes = []
        countries = [norm_country(c) or c for c in places.get("countries") or []]
        cities = places.get("regions_cities") or places.get("cities") or []
        modes = [str(m).lower() for m in places.get("modes") or []]
        if isinstance(cities, str):
            cities = [cities]
        lanes += _place_lanes(search, cities, countries)
        if "remote" in modes:
            for cc in countries or [None]:
                lanes.append({"name": f"remote {cc or ''}".strip(), "remote": True, "country": cc, "pts": 3})
        sc["lanes"] = lanes
    sc["record_skills"] = [str(x) for x in (record_skills or []) + (credentials or []) if x]  # what may be called "yours"
    if not sc.get("must_have_skills") and record_skills:
        sc["must_have_skills"] = {s: 1 for s in record_skills[:25]}
        sc.setdefault("skill_cap", 3)
    if pack:
        sc = apply_pack(sc, pack, level=goal.get("level"), have_skills=record_skills, credentials=credentials,
                        own_titles=own_titles)
    if not sc.get("recency"):
        sc["recency"] = [{"max_hours": 72, "pts": 2}, {"max_hours": 168, "pts": 1}, {"min_hours": 720, "pts": -2}]
    pay = dict(sc.get("pay") or {})
    if not pay.get("floor") and not pay.get("floors"):
        floors = {}
        for b in ((answers.get("pay") or {}).get("by_region") or []):
            if isinstance(b, dict) and b.get("floor") and _num(b["floor"]):
                yearly = _num(b["floor"]) * (HOURS_PER_YEAR if str(b.get("unit", "")).startswith("hour") else 1)
                cur = str(b.get("currency") or "").upper() or None
                if cur and cur not in floors:
                    floors[cur] = yearly
                if not pay.get("floor"):
                    pay.update(floor=yearly, currency=cur)
        if floors:
            pay["floors"] = floors
        pay.setdefault("below_floor", "drop")
    pay = _yearly_pay(pay)
    sc["pay"] = pay
    sched = answers.get("schedule") or {}
    fit = dict(sc.get("schedule_fit") or {})
    for k in ("nights", "weekends", "on_call", "rotating_shifts", "split_shifts", "overtime"):
        if k not in fit and _yes(sched.get(k)) is False:
            fit[k] = False
    if "travel_ok_percent" not in fit and _num(sched.get("travel_ok_percent")) is not None:
        fit["travel_ok_percent"] = _num(sched.get("travel_ok_percent"))
    lift = _num((answers.get("field") or {}).get("lift_limit"))
    if lift and "lift_limit" not in fit:
        fit["lift_limit"] = lift
    el = answers.get("eligibility") or {}
    dl = el.get("drivers_licence")
    if "drivers_licence" not in fit:
        has_dl = _yes(dl.get("has")) if isinstance(dl, dict) else _yes(dl)
        if has_dl is False:
            fit["drivers_licence"] = False
    sc["schedule_fit"] = fit
    sc.setdefault("off_lane", "drop" if sc.get("lanes") else "keep")
    pol["scoring"] = sc
    return pol


# ---------------------------------------------------------------- parts

def _place_lanes(search: dict, cities, countries: list) -> list[dict]:
    """One lane per place the person named. With a known position the lane is a circle, so suburbs count and a
    town of the same name far away does not; otherwise the name itself is matched."""
    out: list[dict] = []
    done: set[str] = set()
    default_cc = countries[0] if countries else None

    def add(text: str, cc, km):
        for c in _city_names([text]):
            core = re.sub(r"\b(metro|area|region|greater)\b", "", str(c), flags=re.I).strip(" ,")
            if not core or core.lower() in done:
                continue
            done.add(core.lower())
            reg = where.region_of(text, cc or "")
            at = where.find(f"{core}, {reg}" if reg else core, cc)
            out.append({"name": f"{core} on-site or hybrid", "re": rf"\b{re.escape(core)}\b", "country": cc, "pts": 3,
                        "at": at, "km": km, "place": core, "near": text})
    placed = False
    for p in search.get("places") or []:
        if isinstance(p, dict) and (p.get("center") or p.get("label")):
            placed = placed or bool(p.get("radius"))
            add(str(p.get("center") or p.get("label")), norm_country(p.get("country")) or default_cc, where.radius_km(p.get("radius")))
            if p.get("label"):
                add(str(p["label"]), norm_country(p.get("country")) or default_cc, 12.0)
    for c in cities or []:  # places named next to a centre with its own radius get a small circle
        add(str(c), default_cc, 12.0 if placed else 40.0)
    return out


_ALSO = re.compile(r"^\W*(also|or|and|plus|other|additional|multiple|more)\b|^\s*[+&]|\balso\b", re.I)
_AFTER_CODE = re.compile(r"(?<=[\s,][A-Z]{2})\s*[,–-]\s*")  # "Lihue, HI - Phoenix, AZ": two places, and nothing says how they relate


def _place_fit(job: dict, lane: dict) -> tuple[str, float | None]:
    """("near" | "doubt" | "far" | "unknown", kilometres) for a job and one of the person's places.

    A field can list several places ("Seattle, WA; Phoenix, AZ"): one near is enough. A place in brackets after another
    place ("Kauai, HI (Phoenix, AZ)") is not on that list: the main place decides. "doubt": the field does not tell."""
    cc, jc = norm_country(lane.get("country")), norm_country(job.get("country"))
    at = tuple(lane["at"]) if lane.get("at") else None
    if at and jc and cc and jc != cc:
        return "far", 99999.0
    limit = float(lane.get("km") or 40) + 1
    name = rx(lane["re"]) if lane.get("re") and _ok_re(lane["re"]) else None
    home = where.region_of(str(lane.get("near") or ""), cc or "")

    if not at and not home:  # a pattern written by hand in policy.yaml, or a country without a map: it reads the whole field
        return ("near" if name and name.search(str(job.get("location") or "")) else "unknown"), None

    def away(region: str) -> bool:
        return bool(at and region != home and not where.region_within(at, region, cc, limit + 25))

    def one(text: str) -> tuple[str, float | None]:
        spot = where.find(text, cc, at) if at else None
        if spot:
            d = where.km(at, spot)
            if d <= limit:
                return "near", d
            rest = [where.find(x, cc, at) for x in _AFTER_CODE.split(text)[1:]]
            return ("doubt", None) if any(x and where.km(at, x) <= limit for x in rest) else ("far", d)
        if name and name.search(text):
            others = where.regions_in(text, cc or "") - {home}
            if home and any(away(r) for r in others):  # the name of the person's town, next to a state that is far away
                return ("doubt" if home in where.regions_in(text, cc or "") else "far"), None
            return "near", None
        return "unknown", None

    def part(main: str, aside: str) -> list[tuple[str, float | None]]:
        inner = [one(m) for m, _ in where.split_places(aside)] if aside else []
        if not any(v in ("near", "far", "doubt") for v, _ in inner):  # "Mississauga (ON)", "Denver (Hybrid)"
            return [one(f"{main}, {aside}" if aside else main)]
        if _ALSO.search(aside):
            return [one(main)] + inner
        region = where.region_of(main, cc or "")
        got = one(main)
        hope = any(v in ("near", "doubt") for v, _ in inner)
        if got[0] == "far" and not region and where.region_of(aside, cc or ""):  # "Surprise (Phoenix, AZ)": the state is said once
            got = one(f"{main}, {where.region_of(aside, cc or '')}")
            return [got if got[0] == "near" else ("doubt", None) if hope else ("far", None)]
        if got[0] != "unknown":
            return [got]
        if region and away(region):
            return [("far", None)]
        if not region or region == home and "," not in main:  # "Hybrid (...)", "Saint Example Hospital (...)", "Arizona (...)"
            return inner
        return [("doubt", None) if hope else ("far", None)]

    got = [x for main, aside in where.split_places(str(job.get("location") or "")) for x in part(main, aside)]
    for want in ("near", "doubt", "far"):
        hits = [d for v, d in got if v == want]
        if hits:
            return want, min((d for d in hits if d is not None), default=None)
    return "unknown", None


def _city_names(entries) -> list[str]:
    """Place names from free text: "Hamilton, ON" -> Hamilton; "Ontario: Hamilton, Burlington" -> Hamilton, Burlington."""
    out: list[str] = []
    for e in entries or []:
        text = str(e or "")
        if ":" in text:
            text = text.split(":", 1)[1]
        parts = [x.strip() for x in re.split(r"[,;/]| and ", text) if x.strip()]
        names = [x for x in parts if not re.fullmatch(r"[A-Z]{2,3}", x)]
        for x in names or parts[:1]:
            if x not in out:
                out.append(x)
    return out


def _to_yearly(v, unit: str = "") -> float | None:
    """A pay figure as yearly. Hourly when the unit says so, or when the figure is too small to be a year's pay."""
    x = _num(v)
    if x is None:
        return None
    return x * HOURS_PER_YEAR if str(unit).lower().startswith("hour") or 0 < x < 1000 else x


def _yearly_pay(pay: dict) -> dict:
    """Policy floors are often written per hour (CAD: 22). Scoring compares yearly figures, so convert them."""
    unit = str(pay.get("unit") or "")
    for k in ("floor", "target"):
        if pay.get(k) not in (None, ""):
            pay[k] = _to_yearly(pay[k], unit) or pay[k]
    for k in ("floors", "by_lane"):
        if isinstance(pay.get(k), dict):
            pay[k] = {c: (_to_yearly(v, unit) or v) for c, v in pay[k].items()}
    return pay


def pick_lane(job: dict, lanes: list[dict]) -> dict | None:
    loc = str(job.get("location") or "")
    remote = bool(job.get("remote")) or bool(re.search(r"\b(remote|work from home|wfh)\b", loc, re.I))
    closed = doubt = None
    for lane in lanes:
        if lane.get("not_re") and _ok_re(lane["not_re"]) and rx(lane["not_re"]).search(loc):
            continue
        if lane.get("remote"):
            if not remote:
                continue
            want = norm_country(lane.get("country")) or lane.get("country")
            if want and where.remote_open(job, want)[0] == "closed":
                closed = closed or lane
                continue
            if lane.get("re") and _ok_re(lane["re"]) and not rx(lane["re"]).search(loc) and loc.strip().lower() not in ("remote", ""):
                if not (want and re.search(_COUNTRY_WORDS.get(want, "$^"), loc, re.I)):
                    continue
            return lane
        fit, d = _place_fit(job, lane)
        if fit == "near":
            return lane if d is None else {**lane, "distance": round(d)}
        if fit == "doubt" and not doubt:
            doubt = {**lane, "pts": 0, "doubt": f"{PLACE_DOUBT}: the posting says \"{loc[:80]}\", so it may not be near {lane.get('place') or 'your place'}"}
    return doubt or closed or _unplaced(job, lanes, loc)  # a remote role closed to the person: score_job says so


def _unplaced(job: dict, lanes: list[dict], loc: str) -> dict | None:
    """A place that is not on the map: keep the role when it is in the same state or province, or when the
    posting only says "3 Locations". The reason says the distance is not known."""
    placed = [l for l in lanes if l.get("at") and norm_country(l.get("country"))]
    if not placed or job.get("remote"):
        return None
    lane = placed[0]
    cc, jc = norm_country(lane["country"]), norm_country(job.get("country"))
    if jc and jc != cc:
        return None
    if re.fullmatch(r"\s*(\d+|multiple|various|several)\s+locations?\s*", loc, re.I):
        return {"name": f"{UNPLACED}: the posting lists {loc.strip().lower()}", "pts": 0}
    if not loc.strip():
        return {"name": f"{UNPLACED}: the posting gives no town", "pts": 0}
    if where.find(loc, cc):
        return None
    home = {where.region_of(str(l.get("near") or ""), cc) for l in placed} - {None}
    if home and where.region_of(loc, cc) in home and len(re.split(r",", loc)) > 1:
        return {"name": f"{UNPLACED}: check how far {loc.split(',')[0].strip()} is", "pts": 0}
    return None


_COUNTRY_WORDS = {"US": r"\b(united states|usa|u\.s\.|us)\b", "CA": r"\b(canada|canadian)\b",
                  "GB": r"\b(united kingdom|uk|england|scotland|wales)\b", "AU": r"\baustralia\b"}


def max_points(sc: dict) -> float:
    title = max([n(f.get("pts")) for f in sc.get("title_families") or []] + [n((sc.get("adjacent_title") or {}).get("pts")), 0])
    lane = max([n(l.get("pts")) for l in sc.get("lanes") or []] + [0])
    rec = max([n(r.get("pts")) for r in sc.get("recency") or []] + [0])
    total_sk = sum(n(v) for v in (sc.get("must_have_skills") or {}).values())
    skills = min(n(sc.get("skill_cap")) or total_sk, total_sk)
    sched = n((sc.get("schedule_fit") or {}).get("pts"))
    lvl = sc.get("level") or {}
    level = max(n((lvl.get("boost") or {}).get("pts")), n((lvl.get("years_sweet_spot") or {}).get("pts")), 0)
    yrs = n((sc.get("years") or {}).get("sweet_spot_pts"))
    ats = max([n(v) for v in (sc.get("ats_bonus") or {}).values()] + [0])
    return max(1.0, title + lane + rec + skills + sched + max(level, 0) + yrs + ats)


US_STATES = ("AL AK AZ AR CA CO CT DE FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH OK "
             "OR PA RI SC SD TN TX UT VT VA WA WV WI WY DC").split()
NON_FULL = r"\b(contract(or)?|1099|freelance|part[- ]time|temporary|temp\b|per[- ]diem|independent contractor|gig|commission[- ]only)\b"
TYPE_WORDS = {
    "part_time": r"\bpart[- ]time\b", "contract": r"\bcontract(or)?\b|\b1099\b|\bfreelance\b", "temporary": r"\btemporary\b|\btemp\b",
    "casual": r"\bcasual\b|\bper[- ]diem\b|\bon[- ]call\b", "seasonal": r"\bseasonal\b|\bsummer (job|staff)\b",
    "apprenticeship": r"\bapprentice", "internship": r"\bintern(ship)?\b|\bco-?op\b",
}


def wrong_type(job: dict, pol: dict) -> str | None:
    """Person wants full-time only and the title (or a clear line in the posting) says otherwise;
    or the title is a type the person did not list (for example an internship for someone who wants work)."""
    types = pol.get("employment_types") or []
    if not types:
        return None
    title = str(job.get("title") or "")
    if not set(types) - {"full_time", "permanent"}:
        desc = str(job.get("description") or "")[:3000]
        if re.search(NON_FULL, title, re.I):
            return "not full-time (you want full-time only)"
        m = re.search(r"(employment|job|position|contract)\s*type\s*:?\s*(contract(or)?|part[- ]time|temporary|freelance|1099)", desc, re.I) \
            or re.search(r"\b(independent contractor|1099 contractor|this is a contract(or)? (role|position))\b", desc, re.I)
        if m and not re.search(r"\bfull[- ]time\b", title, re.I):
            return "not full-time (you want full-time only)"
        if re.search(TYPE_WORDS["internship"], title, re.I):
            return "internship (you did not list internships)"
        return None
    if "internship" not in types and re.search(TYPE_WORDS["internship"], title, re.I):
        return "internship (you did not list internships)"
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
    for e in bl.get("employers") or bl.get("companies") or []:
        if e and str(e).lower() in comp:
            return f"on your do-not-apply list ({e})"
    for pat in bl.get("title_patterns") or []:
        if _ok_re(str(pat or "")) and rx(str(pat)).search(job.get("title") or ""):
            return f"role kind you skip ({pat})"
    blob = f"{job.get('title', '')} {job.get('description', '')}".lower()
    for ind in (bl.get("industries") or []) + (bl.get("role_kinds") or []):
        if ind and re.search(rf"\b{re.escape(str(ind).lower())}\b", blob):
            return f"industry or role kind you avoid ({ind})"
    for u in bl.get("url_patterns") or []:
        if u and u in (job.get("url") or ""):
            return "source you blocked"
    return None


def years_asked(desc: str) -> int | None:
    yrs = [int(m) for m in re.findall(r"\b(\d{1,2})\+?\s*(?:-|to|–)?\s*(?:\d{1,2}\s*)?\+?\s*years?\s+(?:of\s+)?(?:\w+\s+){0,3}experience",
                                      (desc or "").lower()) if int(m) <= 25]
    return min(yrs) if yrs else None


SCHED_RE = {
    "nights": r"\b(night shifts?|overnight|graveyard|nights)\b",
    "weekends": r"\b(weekends?|saturdays? and sundays?)\b(?!\s+off)",
    "on_call": r"\bon[- ]call\b",
    "rotating_shifts": r"\brotating (shifts?|schedule)\b",
    "split_shifts": r"\bsplit shifts?\b",
    "overtime": r"\b(mandatory overtime|overtime (is )?required)\b",
}
LIFT_RE = re.compile(r"\blift(?:ing)?\b[^.\n]{0,40}?\b(\d{2,3})\s*(lbs?|pounds|kg|kilograms)\b", re.I)
DRIVE_RE = r"\b(valid driver'?s? licen[cs]e|driver'?s licen[cs]e (is )?required|class \d\w? licen[cs]e|cdl\b|must have (a )?(valid )?licen[cs]e)"
TRAVEL_RE = re.compile(r"\b(?:travel|travelling|traveling)\b[^.\n]{0,30}?(\d{1,3})\s*%|(\d{1,3})\s*%\s*(?:of the time\s*)?travel", re.I)


def fit_checks(blob: str, fit: dict) -> tuple[float, list[str]]:
    """Schedule, travel, lifting and licence conflicts between the posting and the person's answers."""
    pen, why = 0.0, []
    step = n(fit.get("conflict_pts")) or -2
    for k, pat in SCHED_RE.items():
        hit = re.search(pat, blob, re.I) or (k == "nights" and OVERNIGHT_RE.search(blob))
        if fit.get(k) is False and hit:
            pen += step
            why.append(f"mentions {k.replace('_', ' ')} (you said no)" if k != "nights" or re.search(pat, blob, re.I)
                       else f"overnight hours ({hit.group(0)}; you said no nights)")
    tr = fit.get("travel_ok_percent")
    if tr is not None:
        for m in TRAVEL_RE.finditer(blob):
            pct = float(m.group(1) or m.group(2))
            if pct > float(tr):
                pen += step
                why.append(f"travel {pct:.0f}% (you accept {float(tr):.0f}%)")
                break
    lim = fit.get("lift_limit")
    if lim:
        for m in LIFT_RE.finditer(blob):
            w = float(m.group(1)) * (2.2 if m.group(2).lower().startswith("k") else 1)
            if w > float(lim) * 1.05:
                pen += step
                why.append(f"asks to lift {m.group(1)} {m.group(2)} (check your limit)")
                break
    if fit.get("drivers_licence") is False and re.search(DRIVE_RE, blob, re.I):
        pen += step
        why.append("asks for a driver's licence (you have none on file)")
    return pen, why


UNCLEAR = "remote, country not clear"
UNPLACED = "distance not known"
PLACE_DOUBT = "check where the work is"
TIER_PTS = {"exact": 10, "close": 8, "stretch": 5}  # out of 10; pack families are "close" or "stretch"


def score_job(job: dict, pol: dict, now: datetime | None = None) -> tuple[float, list[str], str | None]:
    sc = pol.get("scoring") or {}
    title = str(job.get("title") or "").strip()
    if not title:
        return -1, ["no title"], None
    why = blocked(job, pol) or wrong_type(job, pol) or state_limited(job, pol)
    if why:
        return -1, [why], None
    hx = sc.get("hard_exclude_title")
    if _ok_re(hx) and rx(hx).search(title):
        return -1, [f"excluded role ({rx(hx).search(title).group(0)})"], None
    reasons: list[str] = []
    raw = 0.0
    tp = 0
    mt = pol.get("match")
    if mt:
        m, no = titles.check(title, mt["families"], pack=mt.get("pack"), level=mt.get("level"),
                             text=f"{job.get('company') or ''} {job.get('description') or ''}")
        if not m:
            return -1, [f"title outside your families ({no})"], None
        tp = TIER_PTS[m.tier]
        reasons.append({"exact": f"title fits {m.family}", "close": f"close title: {m.why}", "stretch": f"stretch title: {m.why}"}[m.tier])
    else:
        for fam in sc.get("title_families") or []:
            if fam.get("re") and rx(fam["re"]).search(title):
                tp = n(fam.get("pts"))
                reasons.append(f"title fits {fam.get('name')}")
                break
    if not tp:
        adj = sc.get("adjacent_title") or {}
        if _ok_re(adj.get("re")) and rx(adj["re"]).search(title):
            tp = n(adj.get("pts"))
            reasons.append("nearby title")
        elif sc.get("title_families"):
            return -1, ["title outside your families"], None
    raw += tp
    lvl = sc.get("level") or {}
    over = lvl.get("over_level") or {}
    hit_over = _ok_re(over.get("re")) and rx(over["re"]).search(title)
    for k, label in (("over_level", "above your level"), ("under_level", "below your level"), ("boost", "right level")):
        r = lvl.get(k) or {}
        if k == "boost" and hit_over:
            continue
        if _ok_re(r.get("re")) and rx(r["re"]).search(title):
            raw += n(r.get("pts"))
            reasons.append(label)
    desc = str(job.get("description") or "")
    need = years_asked(desc)
    ys = sc.get("years") or {}
    have = _num(ys.get("have"))
    if need is not None and have is not None:
        if need > have:
            if n(ys.get("drop_over_by")) and need - have >= n(ys.get("drop_over_by")):
                return -1, [f"asks {need}+ years, you have {have:g}"], None
            pen = (n(ys.get("over_ask_penalty_per_year")) or 1) * (need - have)
            raw -= pen
            reasons.append(f"asks {need}+ years, you have {have:g}")
        else:
            ss = ys.get("sweet_spot") if isinstance(ys.get("sweet_spot"), list) and len(ys["sweet_spot"]) == 2 else None
            lo, hi = (n(ss[0]), n(ss[1])) if ss else (max(0.0, have - 3), have)
            if n(ys.get("sweet_spot_pts")) and float(lo) <= need <= float(hi):
                raw += n(ys.get("sweet_spot_pts"))
                reasons.append(f"asks {need} years, a fit")
    for rule in sorted(lvl.get("years_required") or [], key=lambda r: -n(r.get("min"))):
        if need is not None and need >= n(rule.get("min")):
            raw += n(rule.get("pts"))
            reasons.append(f"asks {need}+ years")
            break
    lane = pick_lane(job, sc.get("lanes") or [])
    if lane is None and sc.get("lanes"):
        if sc.get("off_lane", "drop") == "drop":
            return -1, ["outside your places"], None
        raw += n(sc.get("off_lane_pts"))
        reasons.append("outside your places")
    elif lane:
        if lane.get("remote"):
            state, note = where.remote_open(job, lane["country"], pol.get("home_region")) if lane.get("country") else ("open", "any country")
            if state == "closed":
                return -1, [f"remote role not open to you: {note}"], None
            if state == "unclear":
                reasons.append(f"{UNCLEAR}: {note}")
            else:
                raw += n(lane.get("pts"))
                reasons.append(f"remote, {note}")
        else:
            raw += n(lane.get("pts"))
            d = lane.get("distance")
            if lane.get("doubt"):
                reasons.insert(0, lane["doubt"])  # first, so that a short list of reasons still shows it
            else:
                reasons.append(lane.get("name", "in your places") if d is None else
                               (f"in {lane.get('place')}" if d < 3 else f"{d} km from {lane.get('place')}"))
            if job.get("place_guess"):
                reasons.append(f"{PLACE_DOUBT}: the posting says only \"{str(job['place_guess'])[:40]}\", the town is from the employer's other jobs")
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
        # Only what is written in the person's record may be called theirs; the rest is what the posting asks for.
        record = " | ".join(str(x).lower() for x in sc.get("record_skills") or [])
        hits = [h for i, h in enumerate(hits) if h.lower() not in [x.lower() for x in hits[:i]]]
        mine = [h for h in hits if re.search(r"(?<![a-z0-9])" + re.escape(h.lower()) + r"(?![a-z0-9])", record)]
        asks = [h for h in hits if h not in mine]
        if mine:
            reasons.append("uses your " + ", ".join(mine[:4]))
        if asks:
            reasons.append("asks for " + ", ".join(asks[:4]))
    for lic in sc.get("required_licences") or []:
        if lic.get("held") or not _ok_re(lic.get("re")):
            continue
        m = rx(lic["re"]).search(desc)
        if m and re.search(r"\b(required|must|mandatory|need|valid|current)\b", desc[max(0, m.start() - 80): m.end() + 80], re.I):
            raw += n(sc.get("missing_licence_pts")) or -2
            reasons.append(f"asks for {lic.get('name')} (not in your record)")
    age = age_hours(job.get("posted_at") or job.get("date_posted"), now)
    if age is not None:
        for r in sc.get("recency") or []:
            if "max_hours" in r and age <= n(r["max_hours"]):
                raw += n(r.get("pts"))
                reasons.append(f"posted {int(age // 24)}d ago")
                break
            if "min_hours" in r and age >= n(r["min_hours"]):
                raw += n(r.get("pts"))
                reasons.append(f"old posting ({int(age // 24)}d)")
                break
    ats = str(job.get("ats") or "").lower()
    bonus = n((sc.get("ats_bonus") or {}).get(ats)) if ats else 0
    if bonus:
        raw += bonus
        reasons.append(f"easy apply route ({ats})")
    pen, fwhy = fit_checks(blob, sc.get("schedule_fit") or {})
    if fwhy:
        if (sc.get("schedule_fit") or {}).get("on_conflict") == "drop":
            return -1, fwhy, None
        raw += pen
        reasons += fwhy
    elif n((sc.get("schedule_fit") or {}).get("pts")):
        raw += n(sc["schedule_fit"]["pts"])
    pay = sc.get("pay") or {}
    yearly, cur, _ = job_pay(job)
    if yearly and (pay.get("floor") or pay.get("floors")):
        cur = cur or COUNTRY_CURRENCY.get(norm_country((lane or {}).get("country")) or norm_country(job.get("country")) or "")
        floors = pay.get("floors") or {}
        floor = None
        lane_floor = (pay.get("by_lane") or {}).get((lane or {}).get("name") or "")
        if lane_floor:
            floor = n(lane_floor)
        elif cur and cur in floors:
            floor = n(floors[cur])
        elif pay.get("floor") and (not cur or not pay.get("currency") or cur == pay.get("currency")):
            floor = n(pay["floor"])
        if floor and yearly < floor:
            if pay.get("below_floor", "drop") == "drop":
                return -1, [f"pay below your floor ({job.get('pay') or int(yearly)})"], None
            raw += n(pay.get("below_pts")) or -2
            reasons.append("pay below your floor")
        elif floor:
            reasons.append("pay at or above your floor")
            if n(pay.get("at_or_above_target_pts")) and pay.get("target") and yearly >= n(pay["target"]):
                raw += n(pay["at_or_above_target_pts"])
    for db in pol.get("deal_breakers") or []:
        if isinstance(db, dict) and _ok_re(db.get("re")) and rx(db["re"]).search(blob):
            return -1, [f"deal breaker: {db.get('name') or db['re']}"], None
    score = round(max(0.0, min(10.0, 10 * raw / max_points(sc))), 1)
    return score, reasons, (lane or {}).get("name")


def score_all(jobs: list[dict], pol: dict, now: datetime | None = None) -> tuple[list[dict], list[dict]]:
    kept, dropped = [], []
    for j in jobs:
        s, reasons, lane = score_job(j, pol, now)
        row = {**j, "fit_score": s, "fit_reasons": reasons, "lane": lane}
        if any(str(r).startswith((UNCLEAR, UNPLACED + ": the posting")) for r in reasons):
            row["unclear"] = True  # shown, never picked: the person checks where it is open
        if not row.get("pay"):
            m = PAY_LINE_RE.search(str(j.get("description") or ""))
            if m:  # show the pay the posting text states when the feed had none
                row["pay"] = m.group(0)
        tidy = pay_words.of(row)
        if tidy != (row.get("pay") or ""):
            row["pay_text"], row["pay"] = row.get("pay") or "", tidy  # the site's own words stay next to it
        (dropped if s < 0 else kept).append(row)
    kept.sort(key=lambda r: str(r.get("posted_at") or ""), reverse=True)
    kept.sort(key=lambda r: -r["fit_score"])
    return kept, dropped
