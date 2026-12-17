"""Answer application-form questions only from the person's answers.yaml; send the rest to them.

classify(label, kind, options) -> (key, meta)
answer(label, prof, ctx, kind, options) -> {"key", "status", "value", "why"}
    status: answered | needs_you | never_tick | file | ignore

Rules (each one fixed a real failure):
- word-boundary matching only ("comp" never matches "company");
- sponsorship negation: "authorized to work WITHOUT sponsorship" is YES for someone who never needs
  sponsorship; "will you REQUIRE sponsorship" is NO. Both are checked before plain work-authorization;
- two questions in one ("are you authorized and will you require sponsorship") goes to the person;
- consents, legal acknowledgements and certifications are never ticked (status never_tick);
  marketing, talent-pool and text-message opt-ins are always No;
- nothing defaults to Yes; unknown or ambiguous questions go to the person;
- essays, "why us", where-do-you-live (when it varies) and conflict questions go to the person.
"""
from __future__ import annotations

import re
from typing import Any

# ---------------------------------------------------------------- the negation-trap table
# Every row is a real wording seen on forms. Tests assert each one. Answers assume a person who is
# allowed to work in the job's country and never needs sponsorship.
TRAPS = [
    ("Are you legally authorized to work in the United States without sponsorship?", "auth_without_sponsorship", True),
    ("Will you now or in the future require sponsorship for employment visa status (e.g., H-1B)?", "requires_sponsorship", False),
    ("Do you require visa sponsorship to work in Canada?", "requires_sponsorship", False),
    ("Are you authorized to work in the country where this job is located?", "work_authorization", True),
    ("Are you NOT authorized to work in the US?", "unknown", None),
    ("Are you authorized to work in the US and will you require sponsorship?", "unknown", None),
    ("Can you work in the UK without needing a visa?", "auth_without_sponsorship", True),
    ("Would you need us to sponsor you?", "requires_sponsorship", False),
    ("Do you have the right to work in Australia?", "work_authorization", True),
    ("I do not require sponsorship now or in the future", "auth_without_sponsorship", True),
    ("Is your work authorization contingent on sponsorship?", "requires_sponsorship", False),
]


def norm(label: str | None) -> str:
    s = (label or "").replace("’", "'").replace(" ", " ")
    s = re.sub(r"\(\s*required\s*\)|\*|\brequired\b\s*$", " ", s, flags=re.I)
    return re.sub(r"\s+", " ", s).strip().lower().strip(" :")


def has(pattern: str, text: str) -> bool:
    return re.search(pattern, text, re.I) is not None


COUNTRY_RE = {
    "US": r"united states|\bu\.\s?s\.?(?=\W|$)|\busa\b|\bamerica\b|\bthe us\b|\bus\b(?=\s*(\?|$|\(|without|for any|or\b|and\b))",
    "CA": r"\bcanada\b|\bcanadian\b",
    "GB": r"united kingdom|\buk\b|\bbritain\b|\bengland\b",
    "AU": r"\baustralia\b",
}
JOB_RE = r"country (where|in which|that) (this|the) (job|role|position)|where (this|the) (role|job|position) is|location of (this|the) (role|job)"
EITHER_RE = r"\beither\b|\bany of\b|us or canada|canada or (the )?us"


def countries_in(text: str) -> tuple[set[str], bool]:
    found = {cc for cc, rx in COUNTRY_RE.items() if has(rx, text)}
    if has(JOB_RE, text):
        found.add("JOB")
    return found, has(EITHER_RE, text)


IGNORE_RE = r"^(search|leave this field blank|captcha)$"
EEO_RE = (r"\b(gender|sex|race|racial|ethnicity|ethnic|hispanic|latin[oax]|veteran|disabilit(y|ies)|disabled|sexual orientation|"
          r"transgender|indigenous|aboriginal|first nations|torres strait|visible minority|self[- ]identif\w*|voluntary self|demographic)\b")
SPONSOR_RE = (r"\bsponsorship\b|\bsponsor (you|an? (immigration|visa)|your|me)\b|\bto sponsor\b|\bsponsor\b(?=\s*\?)|\bh-?1b\b|"
              r"\bvisa\b(?!\s*status)|\bimmigration (sponsor\w*|support)")
NEG_NEED_RE = r"\b(without|not|n't|no longer|never)\b(\s+\S+){0,4}?\s+(requir\w*|need\w*|sponsor\w*)|\bwithout\b"
REQUIRE_RE = r"\b(requir\w*|need\w*|contingent)\b"
AUTH_RE = (r"\b(authori[sz]ed|authori[sz]ation|eligible|eligibility|legally (able|permitted|entitled|allowed)|right to work|"
           r"permission to work|permitted to work|work permit|entitled to work|legal right)\b")
CITIZEN_RE = r"\b(citizenship|immigration status|visa status|residency status|are you a (\w+ )?citizen)\b"
CONSENT_RE = (r"\b(i agree|agree|consent|acknowledg\w*|certif(y|ies)|attest|i confirm|confirm that|accept|i have read|"
              r"i understand|privacy (policy|notice)|terms|data (processing|retention|protection)|gdpr|arbitration|e-?signature|signature)\b")
OPTIN_RE = (r"\b(newsletter|marketing|talent (community|network|pool)|job alerts?|future (job )?opportunities|text messages?|sms|"
            r"whatsapp|promotional|keep (me|my) (in mind|information|details|on file)|contact me about other)\b")
SALARY_RE = r"\b(salary|salaries|compensation|pay|wages?|remuneration|rate of pay|hourly rate|base pay)\b"
SALARY_NOT = (r"\b(willing to accept|within the (posted|stated)|acknowledg\w*|understand|agree|policy|benefits? package)\b|"
              r"range for this (position|role)|are you (comfortable|ok|okay)|work for you|\$\s?\d")
ESSAY_RE = (r"^(why|what|tell|describe|explain|share|please (describe|explain|share|tell|provide)|how (do|would|have|did) you|"
            r"give us|walk us|in (a|one) (few )?(sentence|paragraph)|anything else|additional (information|comments)|cover letter)")
IDENTITY = [
    (r"^(legal )?first name$|^given name$", "first_name"), (r"^(legal )?last name$|^(family name|surname)$", "last_name"),
    (r"^(preferred|nick) ?(first )?name$", "preferred_name"), (r"^(full|legal|your)? ?name$|^full legal name$", "full_name"),
    (r"^(your )?e-?mail( address)?$", "email"), (r"^(mobile |cell |primary |home )?(phone|telephone|mobile)( number)?$", "phone"),
    (r"^linked ?in( profile)?( url)?$", "linkedin"), (r"\bgithub\b", "github"),
    (r"^(personal )?(website|portfolio)( url| link)?$", "website"), (r"^pronouns?$", "pronouns"),
    (r"^(street )?address( line 1)?$|^street$", "street"), (r"^(postal|zip)( code)?$|^zip/postal code$", "postal"),
    (r"^city$", "city"), (r"^(state|province|state/province|region)$", "region"), (r"^country( of residence)?$", "country"),
]


def classify(label: str, kind: str = "text", options: list | None = None) -> tuple[str, dict]:
    t = norm(label)
    kind = (kind or "text").lower()
    if kind == "file":
        return ("file_cover" if has(r"cover", t) else "file_resume" if has(r"resume|\bcv\b|curriculum", t) or not t else "file_unknown"), {}
    if not t or has(IGNORE_RE, t):
        return "ignore", {}
    if has(r"accommodat\w*", t):
        return "accommodation", {}
    if has(EEO_RE, t) and not has(SPONSOR_RE, t) and not has(AUTH_RE, t):
        return "eeo", {"topic": re.search(EEO_RE, t, re.I).group(1)}
    if has(r"background (check|screening)|criminal record check|drug (test|screen)", t):
        return "background_check", {}
    if has(SPONSOR_RE, t) or (has(REQUIRE_RE, t) and has(r"\bvisa\b", t)):
        if has(r"\bnot\b.*\bauthori[sz]ed\b|\bunauthori[sz]ed\b", t) and not has(r"\bwithout\b", t):
            return "unknown", {"why": "negated authorization: yours to answer"}
        if has(AUTH_RE, t) and has(REQUIRE_RE, t) and has(r"\band\b", t) and not has(NEG_NEED_RE, t):
            return "unknown", {"why": "two questions in one: yours to answer"}
        if has(NEG_NEED_RE, t):
            c, anyof = countries_in(t)
            return "auth_without_sponsorship", {"countries": c, "any": anyof}
        if has(REQUIRE_RE, t) or has(r"\bsponsor\b", t):
            c, anyof = countries_in(t)
            return "requires_sponsorship", {"countries": c, "any": anyof}
    if has(CITIZEN_RE, t) and not has(r"^(do|are|have|can) you\b", t):
        return "citizenship", {}
    if has(AUTH_RE, t) and (has(r"\bwork\b|\bemploy", t) or has(r"right to work", t)):
        if has(r"\b(not|n't)\b", t):
            return "unknown", {"why": "negated authorization: yours to answer"}
        c, anyof = countries_in(t)
        return "work_authorization", {"countries": c, "any": anyof}
    if has(r"\breloca\w*", t):
        return "relocation", {}
    if has(r"\b(are you|do you)\b.*\b(located|based|reside|residing|live|living)\b|within commuting distance|commute to", t):
        return "located_in", {}
    if kind in ("checkbox", "radio", "select", "combobox") or has(CONSENT_RE, t):
        if has(OPTIN_RE, t):
            return "marketing_optin", {}
        if has(CONSENT_RE, t):
            return "consent", {}
    if has(SALARY_RE, t) and not has(SALARY_NOT, t):
        return ("salary_hourly" if has(r"hourly|per hour|/hr", t) else "salary"), {}
    if has(r"\bnotice period\b|\bhow much notice\b", t):
        return "notice_period", {}
    if has(r"start date|available to start|when can you start|earliest (possible )?start|date available", t):
        return "start_date", {}
    if has(r"\bhow many years\b|years of (\w+\s){0,3}experience", t):
        return "years_experience", {}
    if has(r"how did you (hear|find|learn)|where did you (hear|find|see)|^source$|referral source", t):
        return "hear_about", {}
    if has(r"\b(referred|referral|who referred)\b", t):
        return "referral", {}
    if has(r"(previously|ever|before) (been )?(employed|worked)|former employee|worked (here|for us) before", t):
        return "previously_employed", {}
    if has(r"conflicts? of interest|relatives?|related to (anyone|an employee)|non-?compete|non-?solicit", t):
        return "conflict", {}
    if has(r"\b(18 years|eighteen|at least 18|over the age of|of legal (working )?age|18 or older)\b", t):
        return "age_18", {}
    if has(r"driver'?s?'? licen[cs]e|driving licen[cs]e", t):
        return "drivers_licence", {}
    if has(r"\b(speak|fluent|fluency|proficien\w*|bilingual)\b", t):
        return "language", {}
    if has(r"highest (level of )?(education|degree)|education level", t):
        return "education_level", {}
    short = len(t.split()) <= 6
    for pat, key in IDENTITY:
        if short and has(pat, t):
            return key, {}
    if has(r"^(current|most recent) (company|employer)", t):
        return "current_company", {}
    if has(r"^(current|most recent) (job )?(title|position)", t):
        return "current_title", {}
    if kind == "textarea" or has(ESSAY_RE, t):
        return "essay", {}
    return "unknown", {}


# ---------------------------------------------------------------- answering

YES_OPT = r"^(yes|y|true|i am\b|i do\b|i have\b|i will\b)"
NO_OPT = r"^(no|n|false|i am not|i do not|i don't|i will not)\b"
DECLINE_OPT = r"decline|prefer not|don't wish|do not wish|choose not|not to (say|disclose|answer|self|identify)|rather not"


def pick_option(options: list | None, want: Any) -> str | None:
    opts = [str(o.get("text") if isinstance(o, dict) else o).strip() for o in (options or [])]
    opts = [o for o in opts if o]
    if not opts:
        return None
    pats = {True: [YES_OPT], False: [NO_OPT], "decline": [DECLINE_OPT]}.get(want) if isinstance(want, (bool, str)) and want in (True, False, "decline") else None
    if pats:
        for p in pats:
            hits = [o for o in opts if re.search(p, o, re.I)]
            if hits:
                return sorted(hits, key=len)[0]
        return None
    w = str(want).strip().lower()
    for o in opts:
        if o.lower() == w:
            return o
    for o in opts:
        if w and (w in o.lower() or o.lower() in w) and len(o) > 2:
            return o
    return None


def _yes(v: Any) -> bool | None:
    if isinstance(v, bool):
        return v
    s = str(v or "").strip().lower()
    if s in ("yes", "y", "true"):
        return True
    if s in ("no", "n", "false"):
        return False
    return None


def _auth_for(answers: dict, cc: str) -> dict | None:
    el = answers.get("eligibility") or {}
    rows = el.get("work_authorization") or (answers.get("places") or {}).get("work_authorization") or []
    if isinstance(rows, dict):
        rows = [{"country": k, **(v if isinstance(v, dict) else {"status": v})} for k, v in rows.items()]
    for r in rows if isinstance(rows, list) else []:
        if not isinstance(r, dict):
            continue
        from .sources.base import norm_country
        if norm_country(r.get("country")) == cc:
            return r
    return None


def _needs_sponsor(answers: dict, cc: str) -> bool | None:
    el = answers.get("eligibility") or {}
    for k in ("sponsorship_now", "sponsorship"):
        v = el.get(k) if k in el else (answers.get("places") or {}).get(k)
        if isinstance(v, dict):
            v = v.get(cc)
        y = _yes(v)
        if y is not None:
            return y
        if isinstance(v, str) and re.search(r"\bno\b|not needed|never", v, re.I):
            return False
    return None


def answer(label: str, answers: dict, ctx: dict | None = None, kind: str = "text", options: list | None = None) -> dict:
    ctx = ctx or {}
    key, meta = classify(label, kind, options)
    res = {"key": key, "label": label, "status": "needs_you", "value": None, "why": meta.get("why", "")}

    def done(value, why=""):
        if options:
            opt = pick_option(options, value)
            if opt is None:
                res.update(status="needs_you", why=f"no option matches {value!r}")
                return res
            value = opt
        elif isinstance(value, bool):
            value = "Yes" if value else "No"
        res.update(status="answered", value=value, why=why)
        return res

    ident = answers.get("identity") or {}
    if key == "ignore":
        res["status"] = "ignore"
        return res
    if key.startswith("file_"):
        res.update(status="file", value="cover" if key == "file_cover" else "resume")
        return res
    if key == "consent":
        res.update(status="never_tick", why="legal and privacy boxes are yours to tick")
        return res
    if key == "marketing_optin":
        if options:
            return done(False, "opt-ins are always left off")
        res.update(status="never_tick", why="opt-ins stay unticked")
        return res
    if key in ("essay", "conflict", "located_in", "accommodation", "unknown", "citizenship"):
        res["why"] = res["why"] or {"essay": "written answers stay in your words", "conflict": "conflict questions are yours",
                                     "located_in": "where-you-live questions are yours", "citizenship": "status questions are yours",
                                     "accommodation": "accommodation questions are yours"}.get(key, "not in your answer bank")
        return res
    job_cc = ctx.get("country")
    if key in ("work_authorization", "auth_without_sponsorship", "requires_sponsorship"):
        cs = set(meta.get("countries") or set()) or {"JOB"}
        ccs = {job_cc if c == "JOB" else c for c in cs}
        if None in ccs or not ccs:
            res["why"] = "cannot tell which country the question means"
            return res
        verdicts = []
        for cc in ccs:
            auth = _auth_for(answers, cc)
            allowed = None
            if auth:
                st = str(auth.get("status") or "").lower()
                allowed = False if re.search(r"\bnot\b|\bno\b|none", st) else (True if st else None)
            need = _needs_sponsor(answers, cc)
            if key == "work_authorization":
                verdicts.append(allowed)
            elif key == "auth_without_sponsorship":
                verdicts.append(None if allowed is None or need is None else (allowed and not need))
            else:
                verdicts.append(need)
        if None in verdicts:
            res["why"] = "your answers do not cover this country"
            return res
        v = any(verdicts) if meta.get("any") else all(verdicts)
        return done(v, "from your work authorization answers")
    if key == "relocation":
        y = _yes((answers.get("places") or {}).get("relocate"))
        return done(y, "from your relocation answer") if y is not None else res
    if key == "background_check":
        y = _yes((answers.get("eligibility") or {}).get("background_check_ok") or (answers.get("eligibility") or {}).get("background_check"))
        return done(y) if y is not None else res
    if key == "age_18":
        y = _yes((answers.get("eligibility") or {}).get("age_18_plus"))
        return done(y) if y is not None else res
    if key == "drivers_licence":
        dl = (answers.get("eligibility") or {}).get("drivers_licence") or {}
        y = _yes(dl.get("has") if isinstance(dl, dict) else dl)
        return done(y) if y is not None else res
    if key == "eeo":
        topic = meta.get("topic", "")
        si = answers.get("self_id") or {}
        hit = None
        for k, v in si.items():
            if k.split("_")[0] in topic or topic.startswith(k.split("_")[0]):
                hit = v
                break
        if hit in (None, ""):
            res["why"] = "self-ID answer not given"
            return res
        if re.search(r"prefer not", str(hit), re.I):
            return done("decline", "you chose prefer not to say")
        return done(hit, "your self-ID answer")
    if key in ("salary", "salary_hourly"):
        pay = answers.get("pay") or {}
        rng = ctx.get("pay_range")
        rule = str(pay.get("posted_range_rule") or "midpoint")
        if rng and rule.startswith("mid") and len(rng) == 2:
            return done(str(round((float(rng[0]) + float(rng[1])) / 2)), "midpoint of the posted range (your rule)")
        for b in pay.get("by_region") or []:
            if b.get("target"):
                return done(str(b["target"]), "your target pay")
        res["why"] = "pay target not set"
        return res
    if key == "notice_period":
        v = (answers.get("schedule") or {}).get("notice_period") or (answers.get("schedule") or {}).get("notice")
        return done(v) if v else res
    if key == "start_date":
        v = (answers.get("schedule") or {}).get("earliest_start")
        return done(v) if v else res
    if key == "hear_about":
        v = (answers.get("how_heard") or {}).get("default_source") or (answers.get("how_heard") or {}).get("search")
        return done(ctx.get("source_label") or v) if (v or ctx.get("source_label")) else res
    if key == "previously_employed":
        past = str((answers.get("employer_checks") or answers.get("employer_questions") or {}).get("worked_for_or_applied_before") or "")
        comp = (ctx.get("company") or "").lower()
        if comp and past and comp.split()[0] in past.lower():
            res["why"] = "you named this employer before: yours to answer"
            return res
        return done(False, "this employer is not in your past employers") if comp else res
    simple = {"first_name": lambda: (ident.get("legal_name") or "").split(" ")[0],
              "last_name": lambda: " ".join((ident.get("legal_name") or "").split(" ")[1:]),
              "full_name": lambda: ident.get("legal_name"), "preferred_name": lambda: ident.get("preferred_name") or ident.get("legal_name"),
              "email": lambda: ident.get("email"), "phone": lambda: ident.get("phone"), "pronouns": lambda: ident.get("pronouns"),
              "linkedin": lambda: (ident.get("links") or {}).get("linkedin"), "github": lambda: (ident.get("links") or {}).get("github"),
              "website": lambda: (ident.get("links") or {}).get("portfolio")}
    if key in simple:
        v = simple[key]()
        return done(v) if v else res
    addr = ((ident.get("addresses") or [{}]) or [{}])[0] or {}
    if key in ("street", "postal", "city", "region", "country"):
        v = addr.get(key)
        return done(v) if v else res
    return res
