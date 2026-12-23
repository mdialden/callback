"""Answer application-form questions only from the person's answers.yaml; send the rest to them.

classify(label, kind, options) -> (key, meta)
answer(label, answers, ctx, kind, options, pack=None, essay_hook=None)
    -> {"key", "label", "status", "value", "why"}
    status: answered   filled from the answer bank (value is the exact option text when options exist)
            needs_you  the person answers (unknown, ambiguous, sensitive, or not in the bank yet)
            never_tick legal, privacy, arbitration, AI-policy, e-signature and certification boxes
            file       attach the resume or cover letter (value says which)
            skip       leave blank on purpose (optional self-ID text the person declined)
            draft      an essay drafted by the essay hook; the person reads it before it is used
            ignore     page widgets, not questions

Order: deterministic bank first (identity, eligibility, the negation-trap table, schedule, physical,
pay, self-ID, employer checks, profession-pack questions, questions saved from earlier forms), then
the person's own written answers, then the optional essay hook (an LLM) for essays only. Unknown
questions always go to the person.

Rules (each one fixed a real failure on a live form):
- word-boundary matching only ("comp" never matches "company");
- sponsorship negation: "authorized to work WITHOUT sponsorship" is YES for someone who never needs
  sponsorship; "will you REQUIRE sponsorship" is NO. Both are checked before plain work-authorization;
- negated authorization ("are you NOT authorized") and two questions in one go to the person;
- "located in X and authorized" is answered only when the person lives in X;
- consents, legal acknowledgements, certifications and signatures are never ticked; marketing,
  talent-pool and text-message opt-ins are always No;
- acknowledging a job condition (posted pay, office days, travel, relocation) is the person's call;
- bot checks ("I am not a robot", "select the answer that follows these instructions") are never answered;
- nothing defaults to Yes; an option list without a clear match goes to the person;
- where-do-you-live questions are answered only when the person allowed it and the place matches
  their home address; addresses are chosen per lane (use_for), never guessed;
- salary: the midpoint of the posted range (their rule), else their target for that region and currency;
- self-ID is asked once and reused; "prefer not to say" picks the decline option;
- "why us" questions that say no AI, essays without a saved answer, conflicts and convictions go to
  the person.
"""
from __future__ import annotations

import re
from datetime import date
from typing import Any, Callable

from .sources.base import norm_country

# ---------------------------------------------------------------- the negation-trap table
# Every row is a real wording seen on forms (employer names removed). Columns: label, key, and the
# answer for a person who may work in the job's country and never needs sponsorship (True = Yes,
# False = No, None = goes to the person). tests/unit/test_decide.py runs every row through answer().
TRAPS = [
    ("Are you legally authorized to work in the United States without sponsorship?", "auth_without_sponsorship", True),
    ("Are you legally authorized to work in the United States without requiring employer visa sponsorship now or in the future?", "auth_without_sponsorship", True),
    ("Are you legally authorized to work in the U.S. without current or future sponsorship?", "auth_without_sponsorship", True),
    ("Are you currently authorized to work in Canada without the need for visa sponsorship, now or in the future?", "auth_without_sponsorship", True),
    ("Are you legally able to work in Canada without sponsorship?", "auth_without_sponsorship", True),
    ("Are you legally authorized to work in the location you are applying without the need of visa sponsorship?", "auth_without_sponsorship", True),
    ("Can you work in the UK without needing a visa?", "auth_without_sponsorship", True),
    ("I do not require sponsorship now or in the future", "auth_without_sponsorship", True),
    ("Are you able to work in the US without visa sponsorship for the next 5 years?", "auth_without_sponsorship", True),
    ("Will you now or in the future require sponsorship for employment visa status (e.g., H-1B)?", "requires_sponsorship", False),
    ("Will you now or in the future require the company to sponsor an immigration case in order to employ you?", "requires_sponsorship", False),
    ("Do you now or in the future require sponsorship to work in Canada?", "requires_sponsorship", False),
    ("Do you require visa sponsorship to work in Canada?", "requires_sponsorship", False),
    ("Do you require sponsorship?", "requires_sponsorship", False),
    ("Would you need us to sponsor you?", "requires_sponsorship", False),
    ("Is your work authorization contingent on sponsorship?", "requires_sponsorship", False),
    ("Do you now, or will you ever, require employment sponsorship to work in the country where this job is located?", "requires_sponsorship", False),
    ("Do you require work authorization support from us?", "requires_sponsorship", False),
    ("Will you require an employer-sponsored work permit or visa?", "requires_sponsorship", False),
    ("Are you authorized to work in the country where this job is located?", "work_authorization", True),
    ("Are you legally authorized to work in the United States?", "work_authorization", True),
    ("Are you legally entitled to work in Canada?", "work_authorization", True),
    ("Do you have the right to work in Australia?", "work_authorization", True),
    ("Are you currently legally authorized to work for any employer in either the US or Canada?", "work_authorization", True),
    ("Are you eligible to work in the United States?", "work_authorization", True),
    ("Do you presently possess documentation to legally work in the U.S.?", "work_authorization", True),
    ("Are you NOT authorized to work in the US?", "unknown", None),
    ("Are you authorized to work in the US and will you require sponsorship?", "unknown", None),
    ("What is the source of your right to work where this role is listed?", "citizenship", None),
    ("Are you located in and able to work in the US without visa sponsorship?", "auth_without_sponsorship", "located"),
    ("If you require visa sponsorship, please specify your current visa", "sponsorship_detail", None),
    ("This hybrid role requires directly executing sponsored media programs. Are you comfortable?", "unknown", None),
]


def norm(label: str | None) -> str:
    s = (label or "").replace("’", "'").replace("\u00a0", " ")
    if re.fullmatch(r"([A-Z][a-z]+){2,}", s.strip()):
        s = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", s)  # "DisabilityStatus"
    s = re.sub(r"\(\s*required\s*\)|\*|\brequired\b\s*$", " ", s, flags=re.I)
    return re.sub(r"\s+", " ", s).strip().lower().strip(" :")


def has(pattern: str, text: str) -> bool:
    return re.search(pattern, text, re.I) is not None


COUNTRY_RE = {
    "US": r"\bus(?= citizen)|united states|\bu\.\s?s\.?(?=\W|$)|\busa\b|\bamerica\b|\b(in|the) us\b|\bus\b(?=\s*(\?|$|\(|/|without|for any|or\b|and\b))",
    "CA": r"\bcanada\b|\bcanadian\b",
    "GB": r"united kingdom|\buk\b|\bbritain\b|\bengland\b",
    "AU": r"\baustralia\b",
    "NZ": r"\bnew zealand\b",
    "IE": r"\bireland\b",
}
JOB_RE = (r"country (where|in which|that) (this|the) (job|role|position)|where (this|the) (role|job|position) is"
          r"|location (where|of) (this|the) (role|job|position)|location (where|that )?you are applying|where this job is located")
RES_RE = (r"country (that|where|in which) you (are|currently) (located|based|reside|live)|country of (your )?residence"
          r"|country you (currently )?reside in|where you are currently based")
EITHER_RE = r"\beither\b|\bany of\b|us or canada|canada or (the )?us|us/canada|u\.s\. or canada"


def countries_in(text: str) -> tuple[set[str], bool]:
    found = {cc for cc, rx in COUNTRY_RE.items() if has(rx, text)}
    if has(JOB_RE, text):
        found.add("JOB")
    if has(RES_RE, text):
        found.add("RES")
    return found, has(EITHER_RE, text)


IGNORE_RE = (r"\bleave (this|it)( field| box)? (blank|empty)\b|\bdo not (fill|complete) (this|in this)\b|^(search|captcha|color|colour|opacity|font size|font family|text edge style|"
             r"background( color)?|window( color)?|transparency|text color)$")
BOT_RE = (r"not an? (automated|bot|robot)|i'?m not a robot|real (human|person)|human being|"
          r"answer that follows these instructions|select the (answer|option) that (?!best|most)|prove you are human")
EEO_RE = (r"\b(gender|sex|race|racial|ethnicity|ethnic|hispanic|latin[oax]|veteran|disabilit(y|ies)|disabled|sexual orientation|"
          r"transgender|lgbtq?\+?|2slgbtqi\+?|indigenous|aboriginal|first nations|torres strait|visible minority|racialized|"
          r"self[- ]identif\w*|voluntary self|demographic|pronouns?)\b")
SPONSOR_RE = (r"\bsponsorship\b|\bspon\w*rship\b|\bsponsor (you|an? (immigration|visa)|your|me)\b|\bto sponsor\b|\bsponsor\b(?=\s*\?)|"
              r"\bh-?1b\b|\bvisa\b(?!\s*status)|\bimmigration (sponsor\w*|case|support)|\bemployer[- ]sponsored\b|"
              r"\bwork authori[sz]ation support\b")
NEG_NEED_RE = r"\b(without|not|n't|no longer|never)\b(\s+\S+){0,4}?\s+(requir\w*|need\w*|sponsor\w*)|\bwithout\b"
REQUIRE_RE = r"\b(requir\w*|need\w*|contingent)\b"
AUTH_RE = (r"\b(authori[sz]ed|authori[sz]ation|eligible|eligibility|legally (able|permitted|entitled|allowed)|right to work|"
           r"permission to work|permitted to work|work permit|entitled to work|legal right|documentation to (legally )?work|legally work)\b")
CITIZEN_RE = (r"\b(citizenship|immigration status|visa status|residency status|work permit status|source of your right|"
              r"are you a (\w+ )?citizen)\b")
LOCATED_RE = (r"\b(you|you're|are you)\b(\s+\S+){0,4}?\s+(currently |physically )?(located|based|residing|reside|live|living)\b|"
              r"\bphysically (based|located|residing)|\breside in\b|\bresiding in\b|\bprimary residence\b")
# "Please confirm that you have availability on these dates" asks about the person's time, not for a signature.
FREE_Q = r"\bconfirm (that )?you (have|are|can|will be) (\w+ ){0,2}(availab\w*|free|able to work)\b"
CONSENT_RE = (r"\b(i agree|agree|consent|acknowledg\w*|certif(y|ies)|attest|i confirm|confirm that|accept|i have read|"
              r"i understand|privacy (policy|notice|statement)|terms|data (processing|retention|protection)|gdpr|arbitration|"
              r"e-?signature|signature|sign(ed)? (here|below)|electronic(ally)? sign)\b")
OPTIN_RE = (r"\b(newsletter|marketing (communications?|emails?|messages)|marketing|talent (community|network|pool)|job alerts?|"
            r"future (job )?opportunities|text messages?|sms|whats ?app|promotional|updates? (about|on)|"
            r"keep (me|my) (in mind|information|details|on file)|contact me about other|(e-?mail|notify|inform|alert|tell|update|contact) me (about|of|on|when|with)|"
            r"keep me (informed|posted|updated)|send me (e-?mails?|news|updates?|alerts?|messages?|information)|future (jobs?|job openings?|roles?|openings?|positions?|vacancies)|retain my (data|information|personal))\b")
CONDITION_RE = (r"\$\s?\d|\bpay range\b|\bsalary range\b|\bcompensation (range|for this)\b|\bdays a week\b|\bin[- ]office\b|"
                r"\bon-?site\b|\bhybrid\b|\breloca\w*|\bposted (salary|pay|range)\b|\bwilling to accept\b|"
                r"\bwithin the (posted|stated)\b|\bis this (acceptable|ok|okay)\b|\bare you (comfortable|ok|okay)\b|\bwork for you\b")
SALARY_RE = r"\b(salary|salaries|compensation|comp|pay|wages?|remuneration|rate of pay|hourly rate|base pay|ote)\b"
SALARY_CTX = r"\b(expect\w*|desir\w*|requir\w*|range|target|looking for|seeking|minimum|what|your|anticipat\w*)\b"
SALARY_BARE = r"^(desired |expected |target |minimum )?(salary|compensation|pay|hourly rate|wage)( expectations?| requirements?| range| \(.*\))?\??$"
SALARY_NOT = (r"(?!.*\bexpect)\b(current (salary|pay|compensation)|previous|last)\b|\b(willing to accept|within the (posted|stated)|acknowledg\w*|understand|transparen\w*|agree|disclos\w*|policy|"
              r"philosophy|benefits? package|history)\b|"
              r"range for this (position|role)|(salary|pay|compensation)( range)? (for this (position|role) )?is\b|"
              r"are you (comfortable|ok|okay)|work for you|\$\s?\d")
ESSAY_RE = (r"^(why|what(?!s ?app)|tell|describe|explain|share|please (describe|explain|share|tell|provide|list)|how (do|would|have|did) you|"
            r"give us|walk us|in (a|one) (few )?(sentence|paragraph)|anything else|additional (information|comments)|cover letter)")
NO_AI_RE = r"\b(no ai|without (using )?ai|not (use|using) ai|ai[- ](generated|written)|chatgpt|in your own words)\b"
YESNO_START = r"^(are|can|could|do|does|did|have|has|will|would|is|were|was|if (required|needed|necessary)|able to|willing to)\b"

IDENTITY = [
    (r"^(legal )?first name( \(legal\))?$|^given name(\(s\)|s)?$|^first$", "first_name"),  # Workday: Given Name(s)
    (r"^(legal )?last name( \(legal\))?$|^(family name(\(s\)|s)?|surname)$|^last$", "last_name"),
    (r"^(what is your )?(preferred|nick) ?(first )?name( or nickname)?\??$", "preferred_name"),
    (r"^(legal |preferred )?middle name( or initial)?$", "middle_name"),
    (r"^(full|legal|your)? ?name$|^full legal name$|^name \(first and last\)$", "full_name"),
    (r"^(your )?e-?mail( address)?$", "email"),
    (r"^(mobile |cell |primary |home )?(phone|telephone|mobile)( number)?$|^phone \(.*\)$", "phone"),
    (r"^(please (provide|share) )?(your |link to your )?linked ?in( profile)?( url| link)?\??$", "linkedin"),
    (r"\bgithub\b", "github"),
    (r"^((personal|other) )?(website|portfolio|personal site)( url| link)?\??$|^website, blog or portfolio$", "website"),
    (r"^address line 2$|^apt|^suite|^unit$", "unit"),
    (r"^(street )?address( line 1)?$|^street$|^mailing address$|^home address$", "street"),
    (r"^((postal|zip)( ?code)?|post ?code)$|^zip/postal code$|^postal ?code/zip$", "postal"),
    (r"^(city|town|city/town)$", "city"),
    (r"^county$", "county"),
    (r"^(state|province|state/province|province/state|region|location \(state\)|state/region)$", "region"),
    (r"^country( of residence)?$", "country"),
]
RESIDENCE_Q = (r"^(location|location \(city\)|current location|city, (state|province)|your location|current city|city of residence|"
               r"where are you (currently )?(located|based)( for work)?|where do you live|what (city|state|province|country) do you (currently )?"
               r"(live|reside) in|which (city|state|province|country) (are you|do you)|where in the \w+ do you live)\??$")

# schedule questions: key in answers.schedule -> pattern
SCHEDULE_Q = [
    ("nights", r"\b(night shifts?|overnight|nights|graveyard)\b"),
    ("weekends", r"\bweekends?\b|\bsaturdays?\b|\bsundays?\b"),
    ("holidays", r"\b(statutory |public )?holidays\b"),
    ("overtime", r"\bovertime\b"),
    ("on_call", r"\bon[- ]call\b"),
    ("split_shifts", r"\bsplit shifts?\b"),
    ("rotating_shifts", r"\brotating (shifts?|schedule)\b"),
]
# physical and environment questions: key in answers.field -> pattern
PHYSICAL_Q = [
    ("lift_limit", r"\blift\w*\b"),
    ("standing_hours", r"\bstand(ing)?\b"),
    ("heights", r"\bheights?\b|\bladders?\b"),
    ("outdoors_heat_cold", r"\boutdoors?\b|\b(all|extreme|inclement) weather\b|\bcold (environment|storage|temperatures)\b|\bfreezer\b|\bheat\b"),
    ("chemicals", r"\bchemicals?\b|\bcleaning (agents|products)\b"),
    ("body_fluids_biohazards", r"\bblood\b|\bbod(il)?y fluids\b|\bbiohazard\w*"),
    ("animals", r"\banimals?\b|\bdogs?\b|\bpets?\b"),
    ("noise", r"\bnois[ey]\b|\bloud\b"),
    ("confined_spaces", r"\bconfined spaces?\b"),
    ("cleanroom", r"\bclean ?room\b"),
    ("own_ppe_uniform", r"\bsteel[- ]toe|\bsafety (boots|shoes)\b|\bppe\b"),
    ("own_tools", r"\bown (hand |power )?tools\b"),
]
OWN_WORDS_Q = [
    ("why_this_work", r"^why (are you interested in|do you want (to work in|a career in)|this (kind of )?(work|field|career))|why did you choose (this|a career)"),
    ("proudest_of", r"\bproud(est)?\b|greatest (achievement|accomplishment)"),
    ("short_bio", r"^tell us about yourself|^(a )?(short |brief )?bio\b|^introduce yourself|^summary$"),
    ("growing_in", r"\bweakness\w*|area(s)? (of|for) (growth|improvement)|working on improving"),
    ("supervisor_would_say", r"\b(manager|supervisor|boss)\b.*\b(say|describe)\b"),
]
EDU_LEVELS = ["doctorate", "master", "bachelor", "associate", "diploma", "certificate", "apprenticeship", "high school", "some high school"]


def classify(label: str, kind: str = "text", options: list | None = None) -> tuple[str, dict]:
    t = norm(label)
    kind = (kind or "text").lower()
    if kind == "file":
        return ("file_cover" if has(r"cover", t) else "file_resume" if has(r"resume|\bcv\b|curriculum", t) or not t else "file_unknown"), {}
    if not t or has(IGNORE_RE, t):
        return "ignore", {}
    if has(BOT_RE, t):
        return "human_check", {}
    if has(r"\baccommodat\w*", t):
        return "accommodation", {}
    if has(r"\b(ccpa|cpra)\b", t) or (has(r"\bcalifornia\b", t) and has(r"\b(resid\w*|applicants?|privacy|consumer)\b", t)):
        return "california_resident", {}
    if has(EEO_RE, t) and not has(SPONSOR_RE, t) and not has(AUTH_RE, t):
        return "eeo", {"topic": re.search(EEO_RE, t, re.I).group(1).lower()}
    located = has(LOCATED_RE, t)
    if has(r"^if\b", t) and has(r"\b(you (selected|chose|answered|said|heard|were|are|have|currently)|yes|no|other|so|applicable)\b", t) \
            and kind in ("text", "textarea", "input", "date", "number") and not has(SPONSOR_RE, t) and not has(AUTH_RE, t) and not has(r"referr|refer(r)?al", t):
        return "conditional", {}
    if has(r"\brelatives?\b|\brelated to (anyone|an employee|any)\b|\bfamily (members?|relations?h?i?p?s?)\b.*\b(work|employ)", t):
        return "relatives", {}
    if has(r"^(what|which|please|provide|enter|your|current|full|mailing|home|permanent)\b", t) and has(r"\baddress\b", t) and not has(r"e-?mail|relocat", t) \
            and not has(r"\bline\b|\bstreet address\b|^(mailing|home) address$", t):
        return "full_address", {}
    if has(r"\b(zip|postal) ?code\b", t) and has(r"^(what|please|enter|your|current|home)\b", t):
        return "postal", {}
    if has(r"\b(time ?zones?|(est|pst|cst|mst|eastern|pacific|central|mountain)( standard)? (time|hours))\b|\bbased in (est|pst|cst|mst)\b", t) \
            and not has(SPONSOR_RE, t):
        return "time_zone", {}
    if has(r"\b(employed by|worked for|work for) (a |the |any )?(government|public sector|federal|state|provincial)\b|"
           r"\b(government|public service|federal|state) (agency|employee|employment|worker)\b", t):
        return "government_employment", {}
    if has(r"^if\b", t) and (has(SPONSOR_RE, t) or has(AUTH_RE, t)) and kind in ("text", "textarea"):
        return "sponsorship_detail", {}
    if has(SPONSOR_RE, t) or (has(REQUIRE_RE, t) and has(r"\bvisa\b", t)):
        if has(r"\bnot\b.*\bauthori[sz]ed\b|\bunauthori[sz]ed\b", t) and not has(r"\bwithout\b", t):
            return "unknown", {"why": "negated authorization: yours to answer"}
        if has(AUTH_RE, t) and has(REQUIRE_RE, t) and has(r"\band\b", t) and not has(NEG_NEED_RE, t):
            return "unknown", {"why": "two questions in one: yours to answer"}
        if has(NEG_NEED_RE, t) and (has(AUTH_RE, t) or has(r"\bwork\b", t) or has(r"^i do not\b", t)):
            c, anyof = countries_in(t)
            return "auth_without_sponsorship", {"countries": c, "any": anyof, "located": located}
        if has(REQUIRE_RE, t) or has(r"\bsponsor\b", t):
            c, anyof = countries_in(t)
            return "requires_sponsorship", {"countries": c, "any": anyof, "located": located}
        if not has(AUTH_RE, t):
            return "unknown", {"why": "sponsorship wording not recognised"}
    if has(CITIZEN_RE, t) and not (has(AUTH_RE, t) and has(r"^(do|are|have|can) you\b", t)):
        return "citizenship", {}
    if has(AUTH_RE, t) and (has(r"\bwork\b|\bemploy", t) or has(r"right to work", t)):
        if has(r"^(what|which|please (describe|specify|explain))\b", t):
            return "citizenship", {}
        if has(r"\b(not|n't)\b", t):
            return "unknown", {"why": "negated authorization: yours to answer"}
        if has(r"\b(requir\w*|need\w*)\b.*\b(support|assistance|sponsor\w*)\b", t):
            c, anyof = countries_in(t)
            return "requires_sponsorship", {"countries": c, "any": anyof, "located": located}
        c, anyof = countries_in(t)
        return "work_authorization", {"countries": c, "any": anyof, "located": located}
    if kind in ("checkbox", "radio", "select", "combobox", "ashby_buttons") or has(CONSENT_RE, t):
        if has(OPTIN_RE, t) and not has(r"\b(privacy|terms|arbitration|signature)\b", t):
            return "marketing_optin", {}
        if has(CONSENT_RE, t) and has(CONDITION_RE, t):
            return "condition_ack", {}
        if has(CONSENT_RE, t) and not has(YESNO_START, t) and (not has(FREE_Q, t) or has(CONSENT_RE, re.sub(FREE_Q, " ", t, flags=re.I))):  # "... and agree to the terms" stays a consent
            return "consent", {}
    if has(r"\breloca\w*", t):
        two = located or has(r"\b(local|live|reside|commut\w*|on-?site|in[- ]office|days?|hybrid|address|and ?/ ?or|assistance|package|expenses?|cover)\b", t)
        return "relocation", {"commute": bool(two)}
    if has(r"\bcommut\w*|\bdays a week\b|\bin[- ]office\b|\bon-?site\b.*\b(able|willing|comfortable)|\b(able|willing|comfortable)\b.*\bon-?site\b", t):
        return "condition_ack", {}
    if has(RESIDENCE_Q, t) or (located and has(r"^(what|which|where)\b", t)):
        return "residence", {"part": "country" if has(r"\bcountry\b", t) else "region" if has(r"\b(state|province)\b", t) else "city"}
    if located:
        return "located_in", {}
    if has(SALARY_RE, t) and has(CONDITION_RE, t) and has(YESNO_START, t):
        return "condition_ack", {}
    if has(SALARY_RE, t) and has(r"\b(current|previous|last|history)\b", t) and not has(r"\bexpect", t):
        return "pay_history", {}
    if has(SALARY_RE, t) and not has(SALARY_NOT, t) and (has(SALARY_CTX, t) or has(SALARY_BARE, t)):
        return ("salary_hourly" if has(r"hourly|per hour|/hr", t) else "salary"), {}
    if has(r"\bnotice period\b|\bhow much notice\b|\bweeks'? notice\b", t):
        return "notice_period", {}
    if has(r"start date|available to start|when (can|could|would) you (be able to )?start|earliest you (can|could|would)( want to| be able to)? start|earliest (possible )?start|date available|availability to start|"
           r"how soon can you start|soonest you can start", t):
        return "start_date", {}
    if has(r"\btravel\b", t) and (has(YESNO_START, t) or has(r"\d+\s*%", t)):
        m = re.search(r"(\d{1,3})\s*%", t)
        return "travel", {"pct": float(m.group(1)) if m else None}
    for k, pat in SCHEDULE_Q:
        if has(pat, t) and (has(YESNO_START, t) or kind in ("radio", "select", "checkbox", "ashby_buttons")) and has(r"\b(work|available|availability|shifts?|schedule|willing|able)\b", t) and not has(r"\bexperience\b", t):
            return "schedule", {"item": k}
    if has(r"\b(full[- ]time|part[- ]time)\b", t) and (has(YESNO_START, t) and len(t.split()) <= 18 and has(
            r"\b(looking|seeking|open to|interested in|available|want|willing|able to work|prefer)\b", t) or has(
            r"^(desired|preferred) (employment|job) type", t)) and not has(r"\bcurrently\b|\bcontract\b|\bmonths?\b|\btemporary\b", t):
        return "employment_type", {"want": "full_time" if has(r"full[- ]time", t) else "part_time"}
    if has(r"\b(how many years|years of (\w+\s){0,4}experience|years experience|yrs of experience)\b", t):
        topic = re.sub(r"^(how many )?years( of)?( (total|overall|professional|relevant|work|related|hands-on|direct))*|experience|"
                       r"do you have|with|in|using|\?|\bthe\b", " ", t)
        topic = re.sub(r"\s+", " ", topic).strip(" ,.")
        return ("years_experience", {}) if not topic or topic in ("this field", "a similar role", "the field", "this role") else ("years_specific", {"topic": topic})
    if has(r"\b(background (check|screening|investigation)|criminal record check|vulnerable sector|police (check|clearance))\b", t):
        return "background_check", {}
    if has(r"\bdrug (test|screen)", t):
        return "drug_test", {}
    if has(r"\bcredit check\b", t):
        return "credit_check", {}
    if has(r"\b(convicted|conviction|criminal (record|offen[cs]e)|pleaded guilty)\b", t):
        return "convictions", {}
    if has(r"\b(terminated|fired|dismissed|let go|asked to resign|laid off|suspended)\b", t) and has(YESNO_START, t):
        return "let_go", {}
    if has(r"\b(18 years|eighteen|at least 18|over the age of|age of majority|of legal (working )?age|18 or older|18\+)\b", t):
        return "age_18", {}
    if has(r"\b(reliable|own|dependable|access to (a|an))\b.*\b(transportation|vehicle|car)\b|\bvehicle\b.*\b(insured|insurance)\b", t):
        return "transport", {}
    if has(r"driver'?s?'? licen[cs]e|driving licen[cs]e|\bclass \d\w? licen[cs]e\b", t):
        return "drivers_licence", {}
    if has(r"\bpassport\b", t):
        return "passport", {}
    if has(r"\bsecurity clearance\b", t):
        return "security_clearance", {}
    if has(r"\b(referred|referral|refer(r)?er|employee refer\w*|who referred)\b", t) and not has(r"how did you (hear|find)", t):
        return "referral", {"bool": bool(has(YESNO_START, t) or options)}
    if has(r"how did you (hear|find|learn|come across|discover)|where did you (hear|find|learn|see|come across)|^source$|referral source|^how did you hear", t):
        return "hear_about", {}
    if has(r"^are you (a |an )?(current(ly)?( an?)?|existing) ([\w&.'-]+ ){1,5}(employee|contractor|team member|associate)\b|^are you a current employee\b", t) \
            and not has(r"\b(former|previous|past|current(ly)? employed)\b", t):
        return "previously_employed", {"now": True}
    if has(r"^are you (currently|presently|now) (employed|working)( here\b| (by|at|for|with) (?!(an?|another|any|the same|more than|one|yourself|someone)\b))", t):  # "... by <this employer>?", not "... by anyone?"
        return "previously_employed", {"now": True}
    if has(r"(previously|ever|before) (been )?(employed|worked|work|interviewed|applied)|(former|previous|past) (employee|contractor|team member)\b|^are you (a |an )?(former|previous|past) ([\w&.'-]+ ){1,5}(employee|contractor|team member|associate)\b|"
           r"worked (here|for us) before|have you (ever )?(worked|applied) (for|at|to|with)", t):
        return "previously_employed", {}
    if has(r"non-?compet(e|ition)|non-?solicit|restrictive (covenant|agreement)|confidentiality agreement|employment agreements?", t):
        return "restrictive_agreement", {}
    if has(r"conflicts? of interest", t):
        return "conflict", {}
    if has(r"\bunion\b", t) and has(YESNO_START, t):
        return "union", {}
    if has(r"^(are you )?(currently )?employed\??$|^are you currently (working|employed)", t):
        return "currently_employed", {}
    if has(r"\bmay we contact\b|\bcontact your (current|present) (employer|supervisor)", t):
        return "may_contact_current", {}
    if has(r"\b(speak|fluent|fluency|proficien\w*|bilingual)\b|\blanguages?\b", t):
        return "language", {}
    if has(r"\btyping speed\b|\bwords per minute\b|\bwpm\b", t):
        return "typing_speed", {}
    for k, pat in PHYSICAL_Q:
        if has(pat, t) and (has(YESNO_START, t) or kind in ("radio", "select", "checkbox", "ashby_buttons")):
            return "physical", {"item": k}
    if has(r"\b(high school|secondary school|ged)\b", t):
        return "high_school", {}
    if has(r"highest (level of )?(education|degree)|education level|level of education|degree level", t):
        return "education_level", {}
    if has(r"^(school|university|college|institution|school name|university name|name of (school|institution))$|school or university", t):
        return "school", {}
    if has(r"^(field of study|major|discipline|area of study)$", t):
        return "field_of_study", {}
    if has(r"\b(graduation (year|date)|year of graduation|grad year)\b", t):
        return "graduation_year", {}
    if has(r"^(degree|degree type|degree obtained|credential)$", t):
        return "degree", {}
    if has(r"\b(certif\w*|licen[cs]e[ds]?|ticket|registration|registered with|accredit\w*)\b", t) and has(YESNO_START + r"|^(do|which)", t):
        return "credential", {}
    short = len(t.split()) <= 7
    for pat, key in IDENTITY:
        if short and has(pat, t):
            return key, {}
    if has(r"^(what is your )?(current|most recent|present)( company| employer)( name)?\??$|^(current )?employer$", t):
        return "current_company", {}
    if has(r"^(current|most recent|present) (job )?(title|position)\??$", t):
        return "current_title", {}
    if has(r"^(do|have|are|can) you (have )?(experience|familiar|worked|used|proficient)\b.*\b(with|in|using)\b", t):
        return "tool_yes_no", {"topic": re.sub(r"^.*\b(with|in|using)\s+", "", t).strip(" ?.")}
    if kind == "textarea" or has(ESSAY_RE, t):
        return "essay", {"no_ai": has(NO_AI_RE, t)}
    return "unknown", {}


# ---------------------------------------------------------------- options

YES_OPT = r"^(yes|y|true|i am\b|i do\b|i have\b|i will\b|i can\b)"
NO_OPT = r"^(no|n|false|i am not|i do not|i don't|i will not|i won't|i cannot|i can't|i have not)\b"
DECLINE_OPT = (r"decline|prefer not|don't wish|do not wish|choose not|not to (say|disclose|answer|self|identify)|rather not|"
               r"i don't want|do not want|not specified|undisclosed|wish not|^no (response|answer)$")
EEO_NO = {
    "veteran": r"\bnot an? (protected )?veteran\b|^i am not\b|^no\b",
    "disability": r"\b(no|not),? i (do not|don't) have\b|^no\b|\bdo not have a disability\b",
    "hispanic": r"\bnot hispanic\b|^no\b",
    "transgender": r"^no\b|\bnot transgender\b|\bcisgender\b",
    "indigenous": r"^no\b|\bnot (an? )?indigenous\b",
    "visible_minority": r"^no\b|\bnot a (member of a )?visible minority\b",
}
EEO_YES = {
    "veteran": r"\bi (am|identify as) (a |one or more )?(protected )?veteran|^yes\b",
    "disability": r"^yes\b|\bi have a disability\b",
}


def _opts(options) -> list[str]:
    out = []
    for o in options or []:
        s = str(o.get("text") if isinstance(o, dict) else o).strip()
        if s and not re.fullmatch(r"(select|choose|please select|--+)\W*.*", s, re.I):
            out.append(s)
    return out


def pick_option(options: list | None, want: Any) -> str | None:
    """The exact option text that expresses `want` (True, False, 'decline', a regex dict or text), or None."""
    opts = _opts(options)
    if not opts:
        return None
    if isinstance(want, str) and want.strip().lower() in ("yes", "no"):
        want = want.strip().lower() == "yes"  # a saved "no" is never "No preference"
    if want is True or want is False:
        word = "yes" if want else "no"
        hits = [o for o in opts if re.search(YES_OPT if want else NO_OPT, o, re.I) and not re.match(r"no (preference|answer|opinion|response)\b", o, re.I)]
        bare = [o for o in hits if re.sub(r"\W", "", o.lower()) in (word, word[0])]
        return bare[0] if bare else hits[0] if len(hits) == 1 else None  # "Yes, with ..." and "Yes, but ...": not ours to choose
    if isinstance(want, dict) and want.get("re"):
        pats = want["re"] if isinstance(want["re"], list) else [want["re"]]
    elif want == "decline":
        pats = [DECLINE_OPT]
    else:
        w = str(want).strip().lower()
        for o in opts:
            if o.lower() == w:
                return o
        hits = [o for o in opts if w and len(o) > 2 and (re.search(rf"(?<!\w){re.escape(w)}(?!\w)", o.lower()) or re.search(rf"(?<!\w){re.escape(o.lower())}(?!\w)", w))]
        if len(hits) > 1:  # "Asian" with "South Asian" and "East Asian" on offer is the person's call; "Asian (not Hispanic)" is not
            hits = [o for o in hits if re.match(rf"{re.escape(w)}(?!\w)", o.lower())]
        return hits[0] if len(hits) == 1 else None
    for p in pats:
        hits = [o for o in opts if re.search(p, o, re.I)]
        if hits:
            return sorted(hits, key=len)[0]
    return None


def bucket(options: list | None, value: float) -> str | None:
    """Pick a range option ('0-2', '3-5', '5+', 'Less than 1 year', '10 or more') holding value."""
    for o in _opts(options):
        s = o.lower().replace("–", "-").replace("$", "")
        s = re.sub(r"(\d),(\d{3})", r"\1\2", s)
        s = re.sub(r"(\d+(?:\.\d+)?)\s*k\b", lambda m: f"{float(m.group(1)) * 1000:g}", s)
        m = re.search(r"(\d+(?:\.\d+)?)\s*(?:-|to)\s*(\d+(?:\.\d+)?)", s)
        if m and float(m.group(1)) <= value <= float(m.group(2)):
            return o
        m = re.search(r"(\d+(?:\.\d+)?)\s*(\+|or more|and (above|up|over)|plus)", s) or re.search(r"(more than|over|at least)\s*(\d+(?:\.\d+)?)", s)
        if m:
            lo = float(m.group(1) if m.group(1)[0].isdigit() else m.group(2))
            if value >= lo + (0.001 if m.group(0).startswith(("more than", "over")) else 0):
                return o
            continue
        m = re.search(r"(less than|under|fewer than)\s*(\d+(?:\.\d+)?)", s)
        if m and value < float(m.group(2)):
            return o
        m = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*(years?)?\s*", s)
        if m and float(m.group(1)) == value:
            return o
    return None


# ---------------------------------------------------------------- reading the bank

def yes(v: Any) -> bool | None:
    if isinstance(v, bool):
        return v
    s = str(v or "").strip().lower()
    if re.match(r"^(yes|y|true|ok|okay|fine|sure)\b", s):
        return True
    if re.match(r"^(no|n|false|none|never|not)\b", s):
        return False
    return None


def num(v: Any) -> float | None:
    m = re.search(r"\d+(?:\.\d+)?", str(v if v is not None else ""))
    return float(m.group(0)) if m else None


def _list(v) -> list:
    if v in (None, ""):
        return []
    return v if isinstance(v, list) else [v]


def _auth_for(answers: dict, cc: str) -> dict | None:
    el = answers.get("eligibility") or {}
    rows = el.get("work_authorization") or (answers.get("places") or {}).get("work_authorization") or []
    if isinstance(rows, dict):
        rows = [{"country": k, **(v if isinstance(v, dict) else {"status": v})} for k, v in rows.items()]
    for r in rows if isinstance(rows, list) else []:
        if isinstance(r, dict) and norm_country(r.get("country")) == cc:
            return r
    return None


def _allowed(answers: dict, cc: str) -> bool | None:
    auth = _auth_for(answers, cc)
    if not auth:
        cits = [norm_country(c) for c in _list((answers.get("eligibility") or {}).get("citizenships"))]
        return True if cc in cits else None
    st = str(auth.get("status") or "").lower()
    if not st:
        return None
    return not re.search(r"\bnot\b|^no\b|\bnone\b|\bneeds?\b", st)


def _needs_sponsor(answers: dict, cc: str) -> bool | None:
    el = answers.get("eligibility") or {}
    vals = []
    for k in ("sponsorship_now", "sponsorship_future", "sponsorship"):
        v = el.get(k) if k in el else (answers.get("places") or {}).get(k)
        if isinstance(v, dict):
            v = v.get(cc, v.get(cc.lower()))
        if v in (None, ""):
            continue
        y = yes(v)
        if y is None and isinstance(v, str) and re.search(r"not needed|never|don't need|do not need", v, re.I):
            y = False
        vals.append(y)
    if True in vals:
        return True
    if False in vals:
        return False
    auth = _auth_for(answers, cc)
    if auth and re.search(r"citizen|permanent", str(auth.get("status") or ""), re.I):
        return False  # citizens and permanent residents never need sponsorship there
    return None


def addresses(answers: dict) -> list[dict]:
    return [a for a in _list((answers.get("identity") or {}).get("addresses")) if isinstance(a, dict) and any(a.values())]


def home_address(answers: dict) -> dict | None:
    addrs = addresses(answers)
    for a in addrs:
        if re.search(r"\bhome\b", str(a.get("label") or ""), re.I):
            return a
    return addrs[0] if len(addrs) == 1 else None


def address_for(answers: dict, ctx: dict) -> dict | None:
    """The address for this role: the one whose use_for names the lane, then the job's region or
    country, then the only address or the one for all roles. Several candidates -> None (ask)."""
    addrs = addresses(answers)
    if not addrs:
        return None
    lane, region = str(ctx.get("lane") or "").lower(), str(ctx.get("region") or "").lower()
    cc = norm_country(ctx.get("country"))
    if lane:
        hit = [a for a in addrs if lane and lane in str(a.get("use_for") or "").lower()]
        if len(hit) == 1:
            return hit[0]
    if region:
        hit = [a for a in addrs if region in (str(a.get("use_for") or "").lower(), str(a.get("region") or "").lower())]
        if len(hit) == 1:
            return hit[0]
    if cc:
        hit = [a for a in addrs if norm_country(a.get("country")) == cc]
        if len(hit) == 1:
            return hit[0]
        if len(hit) > 1:
            addrs = hit
    if len(addrs) == 1:
        return addrs[0]
    alls = [a for a in addrs if re.search(r"\b(all|any|everything|default)\b", str(a.get("use_for") or ""), re.I)]
    return alls[0] if len(alls) == 1 else None


REGION_NAMES = dict(p.split("=") for p in (
    "BC=british columbia|ON=ontario|AB=alberta|QC=quebec|MB=manitoba|SK=saskatchewan|NS=nova scotia|NB=new brunswick|NL=newfoundland and labrador|"
    "PE=prince edward island|YT=yukon|NT=northwest territories|NU=nunavut|AL=alabama|AK=alaska|AZ=arizona|AR=arkansas|CA=california|CO=colorado|"
    "CT=connecticut|DE=delaware|DC=district of columbia|FL=florida|GA=georgia|HI=hawaii|ID=idaho|IL=illinois|IN=indiana|IA=iowa|KS=kansas|KY=kentucky|"
    "LA=louisiana|ME=maine|MD=maryland|MA=massachusetts|MI=michigan|MN=minnesota|MS=mississippi|MO=missouri|MT=montana|NE=nebraska|NV=nevada|"
    "NH=new hampshire|NJ=new jersey|NM=new mexico|NY=new york|NC=north carolina|ND=north dakota|OH=ohio|OK=oklahoma|OR=oregon|PA=pennsylvania|"
    "RI=rhode island|SC=south carolina|SD=south dakota|TN=tennessee|TX=texas|UT=utah|VT=vermont|VA=virginia|WA=washington|WV=west virginia|"
    "WI=wisconsin|WY=wyoming|NSW=new south wales|VIC=victoria|QLD=queensland|TAS=tasmania|ACT=australian capital territory").split("|"))


def _place_words(a: dict) -> list[str]:
    words = [str(a.get(k) or "").lower() for k in ("city", "county", "region") if a.get(k)]
    reg = str(a.get("region") or "").upper()
    if reg in REGION_NAMES:
        words.append(REGION_NAMES[reg])
    cc = norm_country(a.get("country"))
    if cc:
        words.append({"US": "united states", "CA": "canada", "GB": "united kingdom", "AU": "australia"}.get(cc, cc.lower()))
    return [w for w in words if len(w) >= 2]


def _years_total(answers: dict, ctx: dict) -> float | None:
    for v in (ctx.get("years_total"), answers.get("years_experience"), (answers.get("field") or {}).get("years_total")):
        if num(v) is not None:
            return num(v)
    return None


def tool_years(answers: dict) -> dict[str, float]:
    out = {}
    for line in _list((answers.get("field") or {}).get("tool_years")):
        if isinstance(line, dict):
            for k, v in line.items():
                if num(v) is not None:
                    out[str(k).lower()] = num(v)
            continue
        m = re.match(r"\s*(.+?)\s*[:=-]\s*(\d+(?:\.\d+)?)", str(line))
        if m:
            out[m.group(1).lower()] = float(m.group(2))
    return out


def _tool_lookup(answers: dict, topic: str) -> tuple[str, float] | None:
    tys = tool_years(answers)
    for tool, yrs in sorted(tys.items(), key=lambda x: -len(x[0])):
        if re.search(rf"(?<![a-z0-9]){re.escape(tool)}(?![a-z0-9])", topic):
            return tool, yrs
    return None


def _languages(answers: dict) -> dict[str, str]:
    out = {}
    for line in _list((answers.get("field") or {}).get("languages")) + _list(answers.get("languages")):
        m = re.match(r"\s*([A-Za-z ]+?)\s*(?:[:(-]\s*([^)]*))?\)?\s*$", str(line))
        if m:
            out[m.group(1).strip().lower()] = (m.group(2) or "").strip().lower()
    return out


def _current_job(answers: dict) -> dict | None:
    for h in _list(answers.get("history")):
        if isinstance(h, dict) and re.match(r"present|current|now", str(h.get("end") or ""), re.I):
            return h
    return None


# ---------------------------------------------------------------- questions answered once, reused

FILL_WORDS = {"the", "a", "an", "please", "kindly", "of", "so"}
ONE_SPELLING = [(r"\bu\.\s?s\.\s?(a\.?)?(?=\W|$)|\bunited states( of america)?\b|\busa\b", " us "), (r"\bu\.\s?k\.?(?=\W|$)|\bunited kingdom\b", " uk "),
                (r"\blicence", "license"), (r"\bcan't\b|\bcannot\b", "can not"), (r"\bwon't\b", "will not"), (r"n't\b", " not"),
                (r"\bi'm\b", "i am"), (r"\byou're\b", "you are"), (r"\be-mail\b", "email"), (r"\bré?sumé?\b", "resume"), (r"\bper cent\b|%", " percent ")]
NOT_WORDS = {"not", "no", "never", "without", "unable", "except", "unless", "cannot", "neither", "nor", "other", "excluding", "prevent", "refuse", "decline"}
OURS_RE = r"\b(our|we)\b|\bjoin(ing)? us\b|\b(for|with|at|by|to) us\b(?! (citizen|only))|\b(this|the) (company|employer|organi[sz]ation|firm|team|site|office|location|store|branch|plant|clinic)\b"
ROLE_RE = r"\b(this|the) (role|position|job|opportunity|opening|vacancy|posting)\b"
PLACE_RE = r"\b(this|the) (country|state|province|region|city|area)\b|" + JOB_RE
DATED_RE = r"\b(current(ly)?|now|today|available|availability|start|notice|recent(ly)?|next|upcoming|by (jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)\w*|this (week|month|year|summer|winter|spring|fall))\b"
DATED_DAYS = 60
MONTH_RE = r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*"


def signature(question: str) -> list[str]:
    """The question's words, one spelling each. Two questions are the same only when these match in order, so a "not", another
    country, another number or another date always makes a different question."""
    t = norm(question)
    for pat, to in ONE_SPELLING:
        t = re.sub(pat, to, t)
    return [w for w in re.findall(r"[^\W_]+(?:[.,]\d+)?[+#]*", t) if w not in FILL_WORDS]


def same_question(a: str, b: str) -> bool:
    x = signature(a)
    return bool(x) and x == signature(b)


def traps(question: str) -> dict:
    """What changes a question's meaning: how many negations, which countries, numbers and dates."""
    sig = signature(question)
    t = " ".join(sig)
    return {"not": sum(w in NOT_WORDS for w in sig) % 2, "countries": frozenset(cc for cc, rx in COUNTRY_RE.items() if has(rx, t)) |
            (frozenset(["US"]) if "us" in sig and has(r"\b(in|the) us\b|u\.s", norm(question)) else frozenset()),
            "numbers": frozenset(re.findall(r"\d+(?:[.,]\d+)?", t)), "dates": frozenset(re.findall(rf"\b{MONTH_RE}\b", t))}


def scope_of(question: str, key: str = "", company: str = "") -> str:
    """How far one answer reaches: 'role', 'company', 'country' or 'any'."""
    t = norm(question)
    if has(ROLE_RE, t) or key in ("condition_ack", "referral"):
        return "role"
    first = next((w for w in re.findall(r"[a-z0-9]+", (company or "").lower()) if len(w) > 2 and w not in ("the", "inc", "ltd", "llc")), "")
    if has(OURS_RE, t) or key in ("conflict", "previously_employed", "relatives", "residence", "located_in") or (
            first and has(rf"\b{re.escape(first)}\b", t)):
        return "company"
    return "country" if has(PLACE_RE, t) or key in ("work_authorization", "requires_sponsorship", "auth_without_sponsorship", "salary") else "any"


def _past(day: str, today: date) -> bool:
    m = re.search(r"\b(20\d{2})-(\d{1,2})-(\d{1,2})\b", str(day))
    try:
        return bool(m) and date(*map(int, m.groups())) < today
    except ValueError:
        return False


def saved_answer(answers: dict, label: str, ctx: dict | None = None, today: date | None = None) -> tuple[Any, str] | None:
    """(answer, where it came from) when the person has answered this same question before and that answer still holds."""
    ctx, today = ctx or {}, today or date.today()
    for q in reversed(_list(answers.get("new_questions"))):
        if not isinstance(q, dict) or not q.get("question") or q.get("answer") in (None, "") or not same_question(q["question"], label):
            continue
        scope = str(q.get("scope") or scope_of(q["question"]))
        co = lambda v: re.sub(r"[^a-z0-9]", "", str(v or "").lower())  # noqa: E731
        if scope == "role" and (not q.get("role") or str(q["role"]) != str(ctx.get("id") or "")):
            continue
        if scope == "company" and (not q.get("company") or co(q["company"]) != co(ctx.get("company"))):
            continue
        if scope == "country" and (not q.get("country") or norm_country(q["country"]) != norm_country(ctx.get("country"))):
            continue
        at = str(q.get("at") or "")
        if has(DATED_RE, norm(label)) and at:
            try:
                if (today - date.fromisoformat(at[:10])).days > DATED_DAYS:
                    continue  # "are you available now" two months ago says nothing about today
            except ValueError:
                pass
        if _past(q["answer"], today) and has(r"\b(when|date|available|availability|start)\b", norm(label)):
            continue
        where = "your answer" + (f" on {at[:10]}" if at else " on an earlier form") + (f", {q['company']} form" if q.get("company") else "")
        return q["answer"], where
    return None


def save_answers(path, items: list[dict], today: date | None = None) -> list[dict]:
    """Add the person's own answers to me/answers.yaml, each with where and when it was given. `items`: {question, answer, key?,
    company?, country?, role?, options?}. An answer to the same question in the same scope is replaced. Self-ID goes to self_id."""
    from . import yamledit, yamlite
    today = today or date.today()
    data = yamlite.load_file(path) or {}
    rows = [dict(q) for q in _list(data.get("new_questions")) if isinstance(q, dict) and q.get("question") and q.get("answer") not in (None, "")]
    self_id, done = {}, []
    for it in items:
        q, v = str(it.get("question") or "").strip(), it.get("answer")
        if not q or v in (None, ""):
            continue
        t = norm(q)
        slot = next((k for w, k in EEO_KEYS if w in t), None) if classify(q, "select")[0] == "eeo" else None
        if slot:
            self_id[slot] = v
            done.append({"question": q, "answer": v, "scope": "any"})
            continue
        scope = it.get("scope") or scope_of(q, it.get("key") or "", it.get("company") or "")
        new = {"question": re.sub(r"\s+", " ", q), "answer": v, "scope": scope, "at": today.isoformat()}
        for k in ("company", "country", "role"):
            if it.get(k):
                new[k] = str(it[k])
        rows = [r for r in rows if not (same_question(r["question"], q) and str(r.get("scope") or "any") == scope and all(
            str(r.get(k) or "") == str(new.get(k) or "") for k in {"role": ("role",), "company": ("company",), "country": ("country",)}.get(scope, ())))]
        rows.append(new)
        done.append(new)
    changes: dict = {("self_id", k): v for k, v in self_id.items()}
    if len(done) > len(self_id):
        changes[("new_questions",)] = rows
    if changes:
        yamledit.update(path, changes)
    return done


def _pack_question(pack: dict | None, answers: dict, t: str) -> tuple[str, Any] | None:
    pq = (answers.get("field") or {}).get("pack_questions") or {}
    for q in (pack or {}).get("screening_questions") or []:
        if not isinstance(q, dict) or not q.get("match"):
            continue
        try:
            if re.search(q["match"], t, re.I):
                return q.get("key"), pq.get(q.get("key"))
        except re.error:
            continue
    return None


def _round_pay(v: float) -> str:
    if v >= 1000:
        return str(int(round(v / 500.0) * 500))
    return f"{v:.2f}".rstrip("0").rstrip(".")


def pay_range(ctx: dict) -> tuple[float, float, str] | None:
    """(low, high, 'hour'|'year') from ctx['pay_range'] or the posting's pay text ctx['pay']."""
    rng = ctx.get("pay_range")
    if rng and len(rng) == 2:
        lo, hi = float(rng[0]), float(rng[1])
        return lo, hi, "hour" if hi < 300 else "year"
    txt = str(ctx.get("pay") or "")
    nums = []
    for m in re.finditer(r"(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)\s*(k)?", txt, re.I):
        v = float(m.group(1).replace(",", "")) * (1000 if m.group(2) else 1)
        if v >= 7:
            nums.append(v)
    if len(nums) >= 2:
        unit = "hour" if re.search(r"hour|/hr|hourly", txt, re.I) or max(nums) < 300 else "year"
        return min(nums), max(nums), unit
    return None


# ---------------------------------------------------------------- answering

Hook = Callable[[str, dict, dict], "str | None"]


def answer(label: str, answers: dict, ctx: dict | None = None, kind: str = "text", options: list | None = None,
           pack: dict | None = None, essay_hook: Hook | None = None) -> dict:
    ctx = ctx or {}
    answers = answers or {}
    pack = pack or ctx.get("pack")
    key, meta = classify(label, kind, options)
    t = norm(label)
    res = {"key": key, "label": label, "status": "needs_you", "value": None, "why": meta.get("why", "")}
    is_choice = bool(options) or (kind or "").lower() in ("radio", "select", "combobox", "checkbox", "ashby_buttons")

    def done(value, why=""):
        if options:
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                opt = bucket(options, float(value)) or pick_option(options, _round_pay(float(value)))
            else:
                opt = pick_option(options, value)
            if opt is None:
                res.update(status="needs_you", why=f"no option matches {'your answer' if isinstance(value, dict) else {True: 'Yes', False: 'No'}[value] if isinstance(value, bool) else value}")
                return res
            value = opt
        elif isinstance(value, bool):
            value = "Yes" if value else "No"
        elif isinstance(value, float):
            value = _round_pay(value)
        res.update(status="answered", value=value, why=why)
        return res

    def ask(why):
        res.update(status="needs_you", why=why)
        return res

    def yn(v, why, missing):
        y = yes(v)
        return done(y, why) if y is not None else ask(missing)

    ident = answers.get("identity") or {}
    el = answers.get("eligibility") or {}
    sched = answers.get("schedule") or {}
    fld = answers.get("field") or {}
    checks = answers.get("employer_checks") or answers.get("employer_questions") or {}
    places = answers.get("places") or {}

    if key == "ignore":
        res["status"] = "ignore"
        return res
    if key.startswith("file_"):
        if key == "file_unknown":
            return ask("unlabelled or other file: yours to pick")
        res.update(status="file", value="cover" if key == "file_cover" else "resume")
        return res
    if key == "human_check":
        return ask("bot check: yours to answer, never automated")
    if key == "consent":
        res.update(status="never_tick", why="legal and privacy boxes are yours to tick")
        return res
    if key == "marketing_optin":
        if options:
            return done(False, "opt-ins are always no")
        res.update(status="never_tick", why="opt-ins stay unticked")
        return res
    hit = saved_answer(answers, label, ctx) if key != "eeo" else None
    if hit is not None:
        v, where = hit
        if options and isinstance(v, list):
            picks = [o for o in (pick_option(options, x) for x in v) if o]
            if len(picks) == len(v):
                res.update(status="answered", value=picks, why=where)
                return res
            return ask("not every choice you gave before is offered here")
        y = {"yes": True, "no": False, "true": True, "false": False}.get(str(v).strip().lower())
        return done(y if (y is not None and is_choice) else v, where)
    if key == "condition_ack":
        return ask("accepting a job condition (pay, office days, travel, relocation) is yours")
    if key == "conditional":
        res.update(status="skip", why="only if the question before it applies to you")
        return res

    pq = _pack_question(pack, answers, t)
    if pq and pq[1] not in (None, "") and key in ("unknown", "credential", "tool_yes_no", "physical", "essay", "years_specific"):
        y = yes(pq[1])
        return done(y if (y is not None and is_choice) else pq[1], f"your answer to the {pq[0]} question")

    if key == "essay":
        if meta.get("no_ai"):
            return ask("the employer asks for no AI: write this one yourself")
        own = answers.get("own_words") or {}
        for k, pat in OWN_WORDS_Q:
            if has(pat, t) and own.get(k):
                return done(str(own[k]), "your own words, saved in onboarding")
        if essay_hook and not has(r"\bwhy (us|our|this company|do you want to work (here|for|at))\b", t):
            try:
                draft = essay_hook(label, answers, ctx)
            except Exception as e:  # noqa: BLE001
                return ask(f"essay drafting failed ({e.__class__.__name__}): yours to write")
            if draft:
                res.update(status="draft", value=draft, why="drafted from your record; read it and run the claims check first")
                return res
        return ask("this choice is yours" if options else "written answers stay in your words")
    if key in ("unknown", "accommodation", "conflict", "convictions", "sponsorship_detail", "pay_history", "file_unknown"):
        if key == "sponsorship_detail":
            need = any(_needs_sponsor(answers, c) for c in ("US", "CA", "GB", "AU") if _needs_sponsor(answers, c) is not None)
            if not need and not options:
                res.update(status="skip", why="only for people who need sponsorship; you do not")
                return res
        if key == "convictions":
            v = el.get("convictions_to_disclose")
            if yes(v) is False or re.fullmatch(r"\s*(none|no|nothing)\s*", str(v or ""), re.I):
                return done(False, "you have nothing to disclose")
        if key == "conflict":
            v = checks.get("conflicts_of_interest")
            if yes(v) is False:
                return done(False, "you have no conflicts of interest on file")
        return ask(res["why"] or {"accommodation": "accommodation questions are yours",
                                  "conflict": "conflict questions are yours", "convictions": "conviction questions are yours",
                                  "pay_history": "pay history is yours to share or not",
                                  "sponsorship_detail": "visa detail is yours"}.get(key, "not in your answer bank yet"))
    if key == "citizenship":
        cits = _list(el.get("citizenships"))
        m = re.search(r"^are you an? (\w+ )?citizen", t)
        if m and cits:
            c, _ = countries_in(t)
            if len(c) == 1 and "JOB" not in c and "RES" not in c:
                return done(next(iter(c)) in {norm_country(x) for x in cits}, "from your citizenships")
        if not is_choice and cits and has(r"^what('?s| is) your citizenship\??$|^citizenship\??$", t):
            return done(", ".join(map(str, cits)), "your citizenships")
        return ask("status questions are yours")

    job_cc = norm_country(ctx.get("country"))
    home = home_address(answers)
    home_cc = norm_country((home or {}).get("country"))
    if key in ("work_authorization", "auth_without_sponsorship", "requires_sponsorship"):
        cs = set(meta.get("countries") or set()) or {"JOB"}
        ccs = set()
        for c in cs:
            ccs.add(job_cc if c == "JOB" else home_cc if c == "RES" else c)
        if None in ccs or not ccs:
            return ask("cannot tell which country the question means")
        if meta.get("located") and (not home_cc or ccs != {home_cc}):
            return ask("asks where you live as well: yours to answer")
        verdicts = []
        for cc in ccs:
            allowed, need = _allowed(answers, cc), _needs_sponsor(answers, cc)
            if key == "work_authorization":
                verdicts.append(allowed)
            elif key == "auth_without_sponsorship":
                verdicts.append(None if allowed is None or need is None else (allowed and not need))
            else:
                verdicts.append(need)
        if None in verdicts:
            return ask("your answers do not cover this country")
        v = any(verdicts) if meta.get("any") else all(verdicts)
        if key == "work_authorization" and any(re.search(r"\bsponsor", o, re.I) for o in _opts(options)):  # "Yes, no restriction" / "Yes, but I will need sponsorship": two questions in one list
            needs = [_needs_sponsor(answers, cc) for cc in ccs]
            free = [o for o in _opts(options) if re.search(YES_OPT, o, re.I) and (not re.search(r"\bsponsor", o, re.I) or re.search(r"\b(without|no|not|never|n't)\b[^,;]*\bsponsor", o, re.I))]
            if v and not any(n is None or n for n in needs) and len(free) == 1:
                return done(free[0], "from your work authorization answers")
            return ask("the choices mix work permission and sponsorship: yours to pick")
        return done(v, "from your work authorization answers")
    if key == "relocation":
        if meta.get("commute") or ctx.get("local"):
            return ask("relocation on a local role is unclear: yours")
        return yn(places.get("relocate"), "from your relocation answer", "relocation not answered yet")
    if key in ("residence", "located_in"):
        rule = str(places.get("forms_may_say_where_i_live") or "").lower()
        if yes(rule) is not True:
            return ask("where-you-live questions are yours (your rule)")
        if not home:
            return ask("no home address on file")
        if key == "residence":
            part = meta.get("part")
            if part == "country":
                return _country(home.get("country"), options, done, ask, "your home address")
            if part == "region":
                return done(home.get("region"), "your home address")
            return done(", ".join(x for x in (home.get("city"), home.get("region")) if x), "your home address")
        words = _place_words(home)
        asked = re.sub(r"^.*\b(located|based|reside|residing|live|living|residence)\b( (in|within|near))?( the)?", "", t).strip(" ?.")
        if asked and any(re.search(rf"\b{re.escape(w)}\b", asked) for w in words):
            return done(True, "your home address is there")
        c, _ = countries_in(t)
        if home_cc and c and home_cc in c and len(c) == 1:
            return done(True, "your home address is in that country")
        return ask("the place asked is not your home address: yours to answer")
    if key == "time_zone":
        def tz(z):
            z = str(z).lower().strip()
            for word, code in (("eastern", "e"), ("pacific", "p"), ("central", "c"), ("mountain", "m")):
                if z.startswith(word):
                    return code
            m = re.fullmatch(r"([epcm])[sd]?t", z)
            return m.group(1) if m else z
        zones = {tz(z) for z in _list(sched.get("time_zones"))}
        m = re.search(r"\b(est|pst|cst|mst|edt|pdt|cdt|mdt|eastern|pacific|central|mountain)\b", t)
        if has(r"\b(based|located|live|reside)\b", t):
            return ask("asks where you live: yours")
        if zones and m:
            return done(tz(m.group(1)) in zones, "from the time zones you can work")
        return ask("time-zone question: yours")
    if key in ("salary", "salary_hourly"):
        pay = answers.get("pay") or {}
        rule = str(pay.get("posted_range_rule") or "midpoint").lower()
        rng = pay_range(ctx)
        hourly_q = key == "salary_hourly"
        if rng and rule.startswith("mid"):
            mid = (rng[0] + rng[1]) / 2
            if hourly_q and rng[2] == "year":
                mid /= 2080  # posted yearly, asked hourly
            return done(mid, "midpoint of the posted range (your rule)")
        if rng and rule.startswith(("ask", "leave")):
            return ask("your rule says ask you when a range is posted")
        if str(pay.get("no_range_rule") or "target").lower().startswith(("ask", "leave")):
            return ask("your rule says ask you when no range is posted")
        rows = [b for b in _list(pay.get("by_region")) if isinstance(b, dict) and num(b.get("target")) is not None]
        cur = {"US": "USD", "CA": "CAD", "GB": "GBP", "AU": "AUD"}.get(job_cc or "")
        lane = str(ctx.get("lane") or ctx.get("region") or "").lower()
        pick = [b for b in rows if lane and lane in str(b.get("region") or "").lower()] or \
               [b for b in rows if cur and str(b.get("currency") or "").upper() == cur] or (rows if len(rows) == 1 else [])
        if not pick:
            return ask("pay target not set for this region")
        b = pick[0]
        v = num(b["target"])
        unit_h = str(b.get("unit") or "").startswith("hour")
        if hourly_q and not unit_h:
            v = v / 2080
        elif not hourly_q and unit_h and has(r"\b(annual|yearly|per year|a year)\b", t):
            v = v * 2080
        return done(v, f"your target pay for {b.get('region') or b.get('currency')}")
    if key == "notice_period":
        v = sched.get("notice_period") or sched.get("notice")
        return done(v, "your notice period") if v else ask("notice period not answered yet")
    if key == "start_date":
        if (kind or "").lower() == "date":
            v = ctx.get("start_date")
            return done(v, "start date for this application") if v else ask("the form wants a calendar date: yours to pick")
        v = sched.get("earliest_start")
        return done(v, "your earliest start") if v else ask("start date not answered yet")
    if key == "travel":
        ok = num(sched.get("travel_ok_percent"))
        if ok is None:
            return ask("travel not answered yet")
        pct = meta.get("pct")
        if pct is None:
            return done(ok > 0, "from your travel answer") if ok == 0 else ask("travel amount not stated: yours")
        return done(pct <= ok, f"you accept up to {ok:g}% travel")
    if key == "schedule":
        return yn(sched.get(meta["item"]), "from your schedule answers", f"{meta['item'].replace('_', ' ')} not answered yet")
    if key == "employment_type":
        types = [str(x).lower().replace("-", "_").replace(" ", "_") for x in _list((answers.get("goal") or {}).get("employment_types"))]
        if not types:
            return ask("employment types not answered yet")
        return done(meta["want"] in types, "from the kinds of work you want")
    if key == "years_experience":
        v = _years_total(answers, ctx)
        return done(v, "your total years from the record") if v is not None else ask("total years not on file")
    if key == "years_specific":
        hit = _tool_lookup(answers, meta.get("topic", ""))
        if hit:
            return done(hit[1], f"your years with {hit[0]}")
        return ask("years with this skill are not in your bank yet")
    if key == "tool_yes_no":
        hit = _tool_lookup(answers, meta.get("topic", ""))
        if hit:
            return done(hit[1] > 0, f"your years with {hit[0]}")
        return ask("experience with this is not in your bank yet")
    if key == "background_check":
        if has(r"vulnerable sector", t):
            return yn(el.get("vulnerable_sector_ok") or el.get("background_check_ok"), "from your background check answer", "not answered yet")
        return yn(el.get("background_check_ok") or el.get("background_check"), "from your background check answer", "background check not answered yet")
    if key == "drug_test":
        return yn(el.get("drug_test_ok"), "from your drug test answer", "drug test not answered yet")
    if key == "credit_check":
        return yn(el.get("credit_check_ok"), "from your credit check answer", "credit check not answered yet")
    if key == "let_go":
        v = answers.get("let_go_laid_off_suspended_10y")
        if yes(v) is False:
            return done(False, "you said no in onboarding")
        return ask("yours to answer in your own wording")
    if key == "age_18":
        return yn(el.get("age_18_plus"), "from your answer", "not answered yet")
    if key == "transport":
        if has(r"\b(own|insured|insurance)\b", t):
            return yn(el.get("own_vehicle"), "from your vehicle answer", "own vehicle not answered yet")
        return yn(el.get("reliable_transport"), "from your transport answer", "transport not answered yet")
    if key == "drivers_licence":
        dl = el.get("drivers_licence") or {}
        has_dl = yes(dl.get("has") if isinstance(dl, dict) else dl)
        cls = re.search(r"\bclass (\w+)\b|\b(cdl)\b", t)
        if has_dl and cls and isinstance(dl, dict):
            held = str(dl.get("class") or "").lower()
            want = (cls.group(1) or cls.group(2)).lower()
            if not held:
                return ask("licence class not on file")
            return done(want in held.split() or held == want, "from your licence class")
        return done(has_dl, "from your licence answer") if has_dl is not None else ask("driver's licence not answered yet")
    if key == "passport":
        return yn(el.get("passport"), "from your passport answer", "passport not answered yet")
    if key == "security_clearance":
        return yn(el.get("security_clearance"), "from your clearance answer", "clearance not answered yet")
    if key == "referral":
        ref = ctx.get("referrer")
        if meta.get("bool"):
            return done(bool(ref), "a referrer is on this application" if ref else "no referrer on this application")
        return done(ref, "your referrer") if ref else ask("name a referrer only if there is one")
    if key == "hear_about":
        src = ctx.get("source_label")
        dflt = (answers.get("how_heard") or {}).get("default_source")
        if options:
            for cand in (src, dflt):
                if cand:
                    o = pick_option(options, cand)
                    if o:
                        return done(o, "where you found it")
            own = has(r"\b(website|careers?|company|employer)\b", str(src or dflt or "")) and not has(r"\bjob board\b", str(src or dflt or ""))
            site = r"\bcareers? ?(page|site|website)\b|\b(company|corporate|our|employer)('?s)? (web ?)?(site|page)\b|^(your )?website$"
            for pat in ([site] if own else [r"^(?!.*\b(school|university|college|campus|alumni)\b).*\b(job (board|site)|online|internet)"]) + [r"^other\b"]:
                o = pick_option(options, {"re": pat})
                if o:
                    return done(o, "nearest option for where you found it")
            return ask("no option matches where you found it")
        v = src or dflt
        return done(v, "where you found it") if v else ask("source not answered yet")
    if key == "previously_employed":
        past = " ".join(str(h.get("employer") or "") for h in _list(answers.get("history")) if isinstance(h, dict)).lower()
        past += " " + str(checks.get("worked_for_or_applied_before") or "").lower()
        comp = re.sub(r"\b(inc|ltd|llc|corp|co|the)\b\.?", "", (ctx.get("company") or "").lower()).strip()
        if not comp:
            return ask("employer unknown")
        if not past.strip():
            return ask("work history not in your bank")
        if not options and not has(YESNO_START, t):
            return ask("asks for details of earlier work here: yours")
        first = comp.split()[0] if comp.split() else ""
        if first and len(first) > 2 and re.search(rf"\b{re.escape(first)}\b", past):
            return ask("you named this employer before: yours to answer")
        if any(len(w) > 2 and w not in ("the", "inc", "ltd") and has(rf"\b(by|at|for|with) (the )?{re.escape(w)}\b", t) for h in _list(answers.get("history")) if isinstance(h, dict)
               for w in re.findall(r"[a-z0-9]+", str(h.get("employer") or "").lower())[:1]):
            return ask("the question names an employer in your history: yours to answer")
        if has(r"\b(applied|interviewed)\b", t) and not checks.get("worked_for_or_applied_before"):
            return ask("earlier applications are not in your bank")
        return done(False, "this employer is not in your history")
    if key == "full_address":
        addr = address_for(answers, ctx)
        if not addr:
            return ask("several addresses could fit this role: pick one" if len(addresses(answers)) > 1 else "no address on file")
        line = " ".join(str(addr[k]) for k in ("unit", "street") if addr.get(k))
        if not line or not addr.get("city"):
            return ask("your address on file is not complete")
        return done(", ".join(x for x in (line, addr.get("city"), " ".join(str(addr[k]) for k in ("region", "postal") if addr.get(k)),
                                          COUNTRY_NAME.get(norm_country(addr.get("country")) or "", addr.get("country"))) if x), "your address on file")
    if key == "relatives":
        return yn(checks.get("relatives_at_employers"), "from your answer", "yours to answer")
    if key == "restrictive_agreement":
        v = checks.get("restrictive_agreements")
        if yes(v) is False:
            return done(False, "you have no such agreements")
        return ask("you have an agreement on file: yours to answer" if v else "not answered yet")
    if key == "government_employment":
        return yn(checks.get("government_employment"), "from your answer", "not answered yet")
    if key == "union":
        return yn(checks.get("union_member") if has(r"\b(are you|member)\b", t) else checks.get("willing_to_join_union"),
                  "from your union answer", "union question not answered yet")
    if key == "currently_employed":
        hist = _list(answers.get("history"))
        if not hist:
            return ask("work history not in your bank")
        return done(_current_job(answers) is not None, "from your work history")
    if key in ("current_company", "current_title"):
        cj = _current_job(answers)
        v = (cj or {}).get("employer" if key == "current_company" else "title")
        return done(v, "your current job") if v else ask("no current job on file")
    if key == "may_contact_current":
        cj = _current_job(answers)
        return yn((cj or {}).get("may_contact"), "from your history answer", "not answered yet")
    if key == "language":
        langs = _languages(answers)
        asked = [l for l in re.findall(r"[a-z]+", t) if l in LANGS]
        if not is_choice and has(r"^(what|which) languages?|^languages?( spoken)?$", t):
            return done(", ".join(l.title() for l in langs), "your languages") if langs else ask("languages not answered yet")
        if not asked or has(r"\bother than\b", t):
            return ask("language question: yours")
        out = []
        for l in asked:
            lvl = langs.get(l)
            if lvl is None:
                out.append(False if langs else None)
            elif re.search(r"native|fluent|professional|full|advanced|bilingual|first", lvl):
                out.append(True)
            else:
                out.append(None)
        if None in out:
            return ask("your level is borderline: yours to answer")
        return done(all(out), "from your languages")
    if key == "typing_speed":
        v = fld.get("typing_speed")
        return done(v, "your typing speed") if v else ask("typing speed not on file")
    if key == "physical":
        item = meta["item"]
        v = fld.get(item)
        if item == "lift_limit":
            lim = num(v)
            m = re.search(r"(\d{2,3})\s*(lbs?|pounds|kg|kilograms)", t)
            if lim is not None and m:
                lim_lb = lim * (2.2 if re.search(r"kg|kilo", str(v), re.I) else 1)
                ask_lb = float(m.group(1)) * (2.2 if m.group(2).startswith("k") else 1)
                return done(ask_lb <= lim_lb * 1.02, "from your lifting limit")
            return ask("lifting question: yours")
        if item == "standing_hours" and v and re.search(r"full shift|all day|any|\d{2}", str(v), re.I):
            return done(True, "from your standing answer")
        return yn(v, "from your answer", f"{item.replace('_', ' ')} not answered yet")
    if key == "credential":
        certs = " | ".join(" ".join(str(x) for x in (c.values() if isinstance(c, dict) else [c]))
                           for c in _list((answers.get("training") or {}).get("certifications"))).lower()
        for l in (pack or {}).get("licences") or []:
            pat = l.get("re") if isinstance(l, dict) else None
            if pat and re.search(pat, t, re.I):
                if certs and re.search(pat, certs, re.I):
                    return done(True, f"you hold {l.get('name')}")
                return ask(f"{l.get('name')} is not in your certifications")
        return ask("certificate question: yours unless it is in your training list by the same name")
    if key == "high_school":
        hs = [e for e in _list(answers.get("education")) if isinstance(e, dict) and re.search(r"high school|secondary|ged", " ".join(str(v) for v in e.values()), re.I)]
        if not hs:
            return ask("high school is not in your bank yet")
        if has(r"\b(name|school)\b", t) and not has(YESNO_START, t):
            return done(hs[0].get("school"), "from your education")
        return done(True, "you finished high school")
    if key in ("education_level", "school", "field_of_study", "graduation_year", "degree"):
        eds = [e for e in _list(answers.get("education")) if isinstance(e, dict) and (e.get("school") or e.get("credential"))]
        if not eds:
            return ask("education not answered yet")
        def rank(e):
            blob = f"{e.get('credential_type') or ''} {e.get('credential') or ''}".lower()
            for i, lv in enumerate(EDU_LEVELS):
                if lv in blob or (lv == "bachelor" and re.search(r"\bb\.?(a|sc|s|com|eng)\b", blob)) or (lv == "master" and re.search(r"\bm\.?(a|sc|s|ba)\b", blob)):
                    return i
            return len(EDU_LEVELS)
        top = sorted(eds, key=rank)[0]
        if key == "education_level":
            r = rank(top)
            label_ = EDU_LEVELS[r] if r < len(EDU_LEVELS) else (top.get("credential_type") or top.get("credential"))
            return done({"re": [rf"\b{label_}"]} if options else str(label_).title(), "your highest education")
        field = {"school": "school", "field_of_study": "field", "degree": "credential", "graduation_year": "finish"}[key]
        v = top.get(field)
        if key == "graduation_year" and v:
            m = re.search(r"(19|20)\d{2}", str(v))
            v = m.group(0) if m else v
        return done(v, "from your education") if v else ask("not in your education answers")
    if key == "california_resident":
        if not home:
            return ask("no home address on file")
        ca = norm_country(home.get("country")) == "US" and str(home.get("region") or "").upper() in ("CA", "CALIFORNIA")
        if options:
            o = pick_option(options, {"re": [r"\b(not|don't|do not)\b.*\breside\b|\bnot a (california )?resident\b|^no\b"]}) if not ca \
                else pick_option(options, {"re": [r"^(yes|i (do )?reside)\b"]})
            return done(o, "from your home address") if o else ask("no option matches")
        if (kind or "").lower() == "checkbox":
            return done(ca, "from your home address")
        return ask("privacy notice for California residents: yours")
    if key == "eeo":
        return _eeo(meta.get("topic", ""), t, answers, options, kind, done, res)
    simple = {"first_name": lambda: ident.get("first_name") or (ident.get("legal_name") or "").split(" ")[0],
              "last_name": lambda: ident.get("last_name") or " ".join((ident.get("legal_name") or "").split(" ")[1:]),
              "full_name": lambda: ident.get("legal_name"),
              "preferred_name": lambda: ident.get("preferred_name") or ident.get("first_name") or (ident.get("legal_name") or "").split(" ")[0],
              "middle_name": lambda: ident.get("middle_name"),
              "email": lambda: ident.get("email"), "phone": lambda: ident.get("phone"), "pronouns": lambda: ident.get("pronouns"),
              "linkedin": lambda: (ident.get("links") or {}).get("linkedin"), "github": lambda: (ident.get("links") or {}).get("github"),
              "website": lambda: (ident.get("links") or {}).get("portfolio")}
    if key in simple:
        v = simple[key]()
        return done(v, "from your contact details") if v else ask(f"{key.replace('_', ' ')} not on file")
    if key in ("street", "unit", "postal", "city", "county", "region", "country"):
        addr = address_for(answers, ctx)
        if not addr:
            return ask("several addresses could fit this role: pick one" if len(addresses(answers)) > 1 else "no address on file")
        v = addr.get(key)
        if key == "unit" and not v:
            res.update(status="skip", why="no unit")
            return res
        if key == "country" and v:
            return _country(v, options, done, ask, f"address for this role ({addr.get('label') or 'on file'})")
        if key == "region" and options and v:
            o = pick_option(options, v) or pick_option(options, REGION_NAMES.get(str(v).upper(), v))
            return done(o, "from the address for this role") if o else ask("no option matches your region")
        return done(v, f"address for this role ({addr.get('label') or 'on file'})") if v else ask(f"address {key} not on file")
    return res


COUNTRY_NAME = {"US": "United States", "CA": "Canada", "GB": "United Kingdom", "AU": "Australia", "NZ": "New Zealand", "IE": "Ireland"}


def _country(v, options, done, ask, why: str):
    """A country as the form writes it: 'US' on file, 'United States of America' or 'USA' on the list."""
    cc = norm_country(v)
    name = COUNTRY_NAME.get(cc or "", str(v or ""))
    if not v:
        return ask("no country on file")
    if not options:
        return done(name, why)
    names = {str(v).lower(), name.lower(), str(cc or "").lower()} | {"US": {"usa", "united states of america", "u.s.", "u.s.a."}, "GB": {"uk", "great britain"}}.get(cc or "", set())
    hit = next((o for o in _opts(options) if re.sub(r"\s*\(.*?\)|\s*\+\d+$", "", o).strip().lower() in names), None)
    return done(hit, why) if hit else ask(f"no option matches {name}")


LANGS = set("english french spanish mandarin cantonese punjabi hindi korean japanese tagalog arabic german portuguese italian "
            "vietnamese farsi persian urdu russian polish ukrainian somali tamil gujarati bengali turkish dutch greek hebrew "
            "swahili amharic".split())

EEO_KEYS = [("orientation", "sexual_orientation"), ("transgender", "transgender"), ("hispanic", "hispanic_latino"),
            ("latin", "hispanic_latino"), ("veteran", "veteran"), ("disab", "disability"), ("pronoun", "pronouns"),
            ("indigenous", "indigenous"), ("aboriginal", "indigenous"), ("first nations", "indigenous"),
            ("visible minority", "visible_minority"), ("racialized", "visible_minority"), ("race", "race_ethnicity"),
            ("racial", "race_ethnicity"), ("ethnic", "race_ethnicity"), ("gender", "gender"), ("sex", "gender")]


def _eeo(topic: str, t: str, answers: dict, options, kind, done, res) -> dict:
    si = answers.get("self_id") or {}
    if "pronoun" in t and (answers.get("identity") or {}).get("pronouns") and not si.get("pronouns"):
        si = {**si, "pronouns": answers["identity"]["pronouns"]}
    k = next((k for w, k in EEO_KEYS if w in t), None)
    if k is None:
        res.update(status="needs_you", why="self-ID question not recognised")
        return res
    v = si.get(k)
    if k == "race_ethnicity" and v in (None, ""):
        v = si.get("race")
    if v in (None, ""):
        res.update(status="needs_you", why="self-ID answer not given yet")
        return res
    rule = str(si.get("nearest_option_rule") or "prefer_not_to_say").lower()
    decline = bool(re.search(r"prefer not|decline|rather not", str(v), re.I))
    if not options:
        if decline:
            res.update(status="skip", why="you chose prefer not to say")
            return res
        if isinstance(v, bool):
            v = "Yes" if v else "No"
        return done(v, "your self-ID answer")
    if decline:
        return done("decline", "you chose prefer not to say")
    y = yes(v)
    short = k.split("_")[0]
    if y is not None:
        pats = ([EEO_YES[short]] if short in EEO_YES else [YES_OPT]) if y else ([EEO_NO[short]] if short in EEO_NO else [NO_OPT])
        o = pick_option(options, {"re": pats})
        if o:
            return done(o, "your self-ID answer")
    else:
        o = pick_option(options, v)
        if o:
            return done(o, "your self-ID answer")
    if rule.startswith("prefer") and pick_option(options, "decline"):
        return done("decline", "no option matches; your rule is prefer not to say")
    res.update(status="needs_you", why="no option matches your self-ID answer: pick the nearest yourself")
    return res


def answer_all(fields: list[dict], answers: dict, ctx: dict | None = None, pack: dict | None = None,
               essay_hook: Hook | None = None) -> list[dict]:
    """Answer a list of {label, kind, options, required} fields; one result per field."""
    out = []
    for f in fields:
        r = answer(f.get("label", ""), answers, ctx, f.get("kind", "text"), f.get("options"), pack=pack, essay_hook=essay_hook)
        r["required"] = bool(f.get("required"))
        out.append(r)
    return out


def needs_you(results: list[dict]) -> list[str]:
    """Plain lines for the Needs you list: required questions without an answer, and new questions to save."""
    return [f"{r['label'][:90]}: {r['why']}" for r in results if r["status"] in ("needs_you", "never_tick", "draft") and r.get("required")]
