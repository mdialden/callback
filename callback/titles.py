"""Does a posting's title fit the work the person asked for, and how closely?

    m = match("Sr. Marketing Operations Technologist", families)     # -> Match(tier="close", ...) or None

Tiers
    exact    their job: every word of a title they gave, in any order, allowing for word forms and short
             forms (Sr., Mgr, Maint. Tech, MLA, AIN) and small typos
    close    the same work under another name: an equal job title (care aide / personal support worker), a
             sister title from the same family in their profession pack, or the same subject with a
             neighbouring role word (specialist / coordinator / analyst)
    stretch  worth a look, not a match: another family in their pack, one step up, or a wide title such as
             "shift supervisor" with nothing to show it is their field

One shared word is never enough: "Marketing" alone does not make a match. A title that names another field
("Starbucks shift supervisor" for a warehouse lead) or a higher level is refused, and the reason is kept so
the search can say what it left out.
"""
from __future__ import annotations

import difflib
import re
from dataclasses import dataclass
from functools import lru_cache

TIER_ORDER = {"exact": 0, "close": 1, "stretch": 2}

# ---------------------------------------------------------------- words

SHORT = [  # short form -> long form, applied to lower-case text
    (r"\bsr\b\.?|\bsnr\b\.?", "senior"), (r"\bjr\b\.?|\bjnr\b\.?", "junior"), (r"\bmgr\b\.?|\bmngr\b\.?", "manager"),
    (r"\basst\b\.?|\bassist\b\.?", "assistant"), (r"\bassoc\b\.?", "associate"), (r"\bcoord\b\.?", "coordinator"),
    (r"\btechs?\b\.?", "technician"), (r"\breps?\b\.?", "representative"), (r"\bspec\b\.?", "specialist"),
    (r"\bsup\b\.?|\bsupv\b\.?|\bsupvr\b\.?|\bspvr\b\.?", "supervisor"), (r"\bdir\b\.?", "director"),
    (r"\bmaint\b\.?", "maintenance"), (r"\bmtce\b\.?", "maintenance"), (r"\bwhse\b\.?|\bwhs\b\.?", "warehouse"),
    (r"\bmktg\b\.?|\bmkt\b\.?", "marketing"), (r"\bops\b\.?", "operations"), (r"\badmin\b\.?", "administrative"),
    (r"\bmfg\b\.?", "manufacturing"), (r"\beng\b\.?", "engineer"), (r"\bcust\b\.?", "customer"), (r"\bsvcs?\b\.?", "service"),
    (r"\bdept\b\.?", "department"), (r"\bmed\b\.?(?=\s+(lab|office|tech|assist))", "medical"),
    (r"\blab\b\.?|\blabs\b", "laboratory"), (r"\bphleb\b\.?", "phlebotomist"), (r"\bappr?\b\.?(?=$|\s*[-,)])", "apprentice"),
    (r"\bheating,?\s+ventilation,?\s*(?:and|&)?\s+air[- ]condition\w*", "hvac"), (r"\bheating (?:and|&) (?:air|cooling)\b(?: conditioning)?", "hvac"),
    (r"\bhvac\s*/?\s*-?r\b", "hvac"), (r"\bh\.v\.a\.c\.?", "hvac"),
    (r"\br\.?p\.?n\b\.?", "registered practical nurse"), (r"\br\.?n\b\.?", "registered nurse"),
    (r"\bl\.?p\.?n\b\.?", "licensed practical nurse"), (r"\bc\.?n\.?a\b\.?", "certified nursing assistant"),
    (r"\bm\.?l\.?a\b\.?", "medical laboratory assistant"), (r"\bm\.?l\.?t\b\.?", "medical laboratory technologist"),
    (r"\bp\.?s\.?w\b\.?", "personal support worker"), (r"\bh\.?c\.?a\b\.?", "health care aide"),
    (r"\ba\.?i\.?n\b\.?", "assistant in nursing"), (r"\bdsw\b", "disability support worker"),
    (r"\bdsp\b", "direct support professional"), (r"\bhha\b", "home health aide"), (r"\bpct\b", "patient care technician"),
    (r"\bcsr\b(?!\s*/)", "customer service representative"), (r"\bcdl\b", "truck driver"), (r"\bhgv\b|\blgv\b", "truck driver"),
    (r"\bflt\b", "forklift"), (r"\bta\b(?=$|\s*[-,(])", "teaching assistant"), (r"\bece\b", "early childhood educator"),
    (r"\bqc\b", "quality control"), (r"\bqa\b", "quality assurance"), (r"\bhr\b", "human resources"),
    (r"\bswe\b", "software engineer"), (r"\bsde\b", "software engineer"), (r"\bcrm\b", "crm"), (r"\bgtm\b", "gtm"),
    (r"\brevops\b", "revenue operations"), (r"\bf\s*&\s*b\b", "food and beverage"), (r"\bfoh\b", "front of house"),
]
SAME = {  # spelling and word forms -> one form
    "labourer": "laborer", "labour": "labor", "centre": "center", "organisation": "organization", "fulfilment": "fulfillment",
    "healthcare": "health care", "homecare": "home care", "agedcare": "aged care", "age": "aged", "caregiver": "carer",
    "warehousing": "warehouse", "warehouseman": "warehouse worker", "warehouseperson": "warehouse worker",
    "phlebotomy": "phlebotomist", "phlebotomists": "phlebotomist", "merchandising": "merchandiser",
    "cashiering": "cashier", "stockperson": "stocker", "stocking": "stocker", "storeperson": "stores person", "foreperson": "foreman",
    "journeyperson": "journeyman", "salesperson": "sales associate", "salesman": "sales associate",
    "facility": "facilities", "repairman": "maintenance technician", "handyperson": "handyman",
    "paediatric": "pediatric", "programme": "program", "programmer": "developer", "bookkeeping": "bookkeeper",
    "cleaning": "cleaner", "custodial": "custodian", "driving": "driver", "accounts": "account", "colleague": "associate",
    "cooperator": "associate", "coworker": "associate", "operator": "operator", "supervising": "supervisor",
    "administration": "administrative", "childcare": "child care", "co-ordinator": "coordinator", "specalist": "specialist",
}
NOISE = set("""a an and the of for in at to with on by or job jobs role position positions opportunity opening openings hiring now needed
wanted full part time fulltime parttime ft pt temporary temp permanent perm casual contract contractor fixed term regular relief seasonal
remote hybrid onsite site home based wfh day days night nights evening evenings overnight morning afternoon weekend weekends week shift shifts
late early 1st 2nd 3rd first second third am pm hour hours hourly hrs per flexible various multiple immediate start urgent new
north south east west central area region city greater suburbs us usa uk canada australia m f d w x non union bilingual
i ii iii iv v 1 2 3 4 5 level grade band""".split())
UNSHIFT = {"shift"}  # noise, except when the person's own title needs it
RANK_UP = {"senior", "lead", "principal", "staff", "chief", "head", "director", "president", "vp", "executive", "superintendent"}
RANK_DOWN = {"junior", "trainee", "apprentice", "intern", "internship", "graduate", "entry", "student", "helper", "beginner"}

SUPPORT, TECH, OFFICE, LEAD, MANAGER, TOP, PRO = "support", "tech", "office", "lead", "manager", "top", "pro"
ROLE = {}
for _g, _w in {
    SUPPORT: "assistant aide helper attendant worker associate operative clerk member crew hand laborer carer handler porter picker "
             "packer stocker cashier server cook barista cleaner custodian janitor housekeeper driver receptionist merchandiser "
             "companion guard person professional phlebotomist collector processor courier selector",
    TECH: "technician mechanic installer operator technologist electrician plumber carpenter welder millwright fitter handyman painter "
          "roofer engineer inspector assembler machinist",
    OFFICE: "specialist coordinator administrator analyst technologist officer advisor strategist consultant representative agent "
            "planner marketer buyer recruiter bookkeeper secretary dispatcher associate manager",
    LEAD: "leader lead supervisor foreman keyholder manager superintendent",
    MANAGER: "manager",
    TOP: "director president vp chief head",
    PRO: "nurse physician doctor teacher educator accountant developer scientist designer architect lawyer therapist pharmacist "
         "surgeon professor engineer practitioner psychologist worker_social radiographer dentist fellow",
}.items():
    for _x in _w.split():
        ROLE.setdefault(_x, set()).add(_g)

# Titles that name the same job. Any member matches any other as "close".
EQUAL: list[tuple[str, ...]] = [
    ("care aide", "health care aide", "health care assistant", "personal support worker", "personal care worker", "personal care assistant",
     "personal care aide", "personal care attendant", "resident care aide", "resident assistant", "nursing assistant", "assistant in nursing",
     "nurse aide", "certified nursing assistant", "home support worker", "home care worker", "home health aide", "personal carer", "aged care worker",
     "disability support worker", "direct support professional", "support worker", "care worker", "care assistant", "carer",
     "residential care officer", "care services assistant", "patient care assistant", "patient care technician", "community care worker",
     "in home carer", "companion carer"),
    ("medical laboratory assistant", "laboratory assistant", "phlebotomist", "specimen processor", "laboratory patient technician", "specimen collector",
     "patient service technician", "accessioning technician", "laboratory aide", "specimen technician", "medical laboratory technician",
     "phlebotomist technician"),
    ("hvac technician", "hvac mechanic", "hvac service", "hvac installer", "refrigeration technician", "refrigeration mechanic",
     "air conditioning technician", "hvac engineer", "hvac specialist"),
    ("maintenance technician", "building maintenance", "facilities technician", "facilities maintenance", "property maintenance", "maintenance mechanic",
     "maintenance worker", "maintenance person", "apartment maintenance", "general maintenance", "handyman", "maintenance engineer",
     "maintenance assistant", "building technician", "maintenance specialist", "building engineer", "maintenance associate"),
    ("electrician", "electrical technician", "journeyman electrician"),
    ("warehouse associate", "warehouse worker", "warehouse operative", "warehouse assistant", "picker packer", "order picker", "material handler",
     "package handler", "warehouse clerk", "fulfillment associate", "order selector", "distribution associate"),
    ("warehouse team leader", "warehouse supervisor", "warehouse shift supervisor", "warehouse shift leader", "warehouse lead", "warehouse shift manager",
     "logistics supervisor", "logistics team leader", "distribution supervisor", "goods in supervisor", "despatch supervisor", "warehouse section leader",
     "warehouse foreman", "shipping supervisor", "inbound supervisor", "outbound supervisor", "fulfillment supervisor"),
    ("forklift operator", "forklift driver", "reach truck operator", "reach truck driver"),
    ("shipper receiver", "shipping clerk", "receiving clerk", "shipping and receiving"),
    ("cashier", "checkout operator", "front end associate", "front end clerk", "checkout assistant"),
    ("sales associate", "retail associate", "store associate", "retail sales associate", "sales advisor", "sales assistant", "retail assistant",
     "shop assistant", "store crew", "store team member", "retail team member", "customer assistant", "retail clerk", "store clerk", "sales clerk"),
    ("grocery clerk", "produce clerk", "grocery associate", "general clerk", "deli clerk", "bakery clerk", "meat clerk", "stock clerk", "stocker",
     "stock associate", "night stocker", "dairy clerk", "seafood clerk", "salad bar clerk", "floral clerk"),
    ("cleaner", "custodian", "janitor", "caretaker", "housekeeper"),
    ("receptionist", "front desk agent", "front desk clerk", "front office assistant"),
    ("administrative assistant", "office assistant", "administrative clerk", "office clerk", "secretary", "office administrator"),
    ("customer service representative", "customer service agent", "customer service advisor", "customer care representative", "call center agent"),
    ("teaching assistant", "teacher assistant", "education assistant", "educational assistant", "paraprofessional", "learning support assistant",
     "teacher aide", "instructional aide"),
    ("truck driver", "lorry driver", "class 1 driver", "class a driver"), ("delivery driver", "courier", "van driver"),
    ("cook", "line cook", "prep cook", "kitchen hand", "kitchen team member"), ("server", "waiter", "waitress", "food and beverage attendant"),
    ("security guard", "security officer"), ("software engineer", "software developer"),
    ("bookkeeper", "accounting clerk", "accounts payable clerk", "account payable clerk"),
    ("shift supervisor", "shift manager", "shift leader", "shift lead"),
    ("marketing automation specialist", "marketing operations specialist", "marketing technologist", "marketing operations manager",
     "marketing automation manager", "marketing systems manager"),
    ("crm specialist", "crm administrator", "crm manager", "crm coordinator", "crm analyst"),
]
# Words that, on their own, do not say what field a job is in.
WIDE = {"shift", "team", "group", "floor", "general", "store", "crew"}
# Subject words that turn up in every field, so sharing only these says nothing.
THIN = {"operations", "service", "services", "support", "business", "project", "program", "digital", "building", "general", "customer", "field"}
# Role words that fit any field. "Cashier" says what the job is; "supervisor" does not.
ANY_FIELD = {"supervisor", "leader", "lead", "manager", "associate", "worker", "assistant", "clerk", "member", "technician", "specialist",
             "operator", "person", "professional", "coordinator", "analyst", "administrator", "officer", "agent", "helper", "attendant", "hand"}


@lru_cache(maxsize=20000)
def clean(text: str) -> str:
    t = (text or "").lower().replace("’", "'").replace("–", " - ").replace("—", " - ")
    for pat, rep in _SHORT:
        t = pat.sub(rep, t)
    return t


_SHORT = [(re.compile(p, re.I), r) for p, r in SHORT]


def _word(w: str) -> str:
    if w in SAME:
        return SAME[w]
    if len(w) > 4 and w.endswith("ies"):
        w = w[:-3] + "y"
    elif len(w) > 3 and w.endswith("s") and not w.endswith(("ss", "us", "is", "sales", "facilities", "operations", "logistics", "goods", "stores")):
        w = w[:-1]
    return SAME.get(w, w)


@lru_cache(maxsize=20000)
def words(text: str) -> tuple[str, ...]:
    """Lower-case words in one spelling, short forms opened up. Keeps the order."""
    out: list[str] = []
    for w in re.findall(r"[a-zà-ÿ0-9][a-zà-ÿ0-9+#']*", clean(text)):
        out += _word(w.removesuffix("'s")).split()
    return tuple(out)


def _parts(title: str) -> list[str]:
    """'Warehouse Lead - Nights (Leeds)' -> ['Warehouse Lead', 'Nights', 'Leeds']; 'Cashier/Cook' -> both sides."""
    t = clean(title)
    return [p.strip() for p in re.split(r"\s+-\s+|[|,:;()\[\]*]|\s@\s|\s/\s|(?<=[a-z]{4})/(?=[a-z]{4})", t) if p.strip()]


def _role_words(ws) -> list[str]:
    return [w for w in ws if w in ROLE]


def _head(title: str) -> str | None:
    """The word that says what the job is: the last role word of the first part that has one."""
    for p in _parts(title):
        r = _role_words(words(p))
        if r:
            return r[-1]
    return None


def _typo(want: str, have: set[str]) -> bool:
    return len(want) >= 7 and bool(difflib.get_close_matches(want, [h for h in have if abs(len(h) - len(want)) <= 1], 1, 0.88))


def _has(phrase, have: set[str]) -> bool:
    return bool(phrase) and all(w in have or _typo(w, have) for w in phrase)


@lru_cache(maxsize=4096)
def _want(title: str) -> tuple[frozenset, frozenset, frozenset]:
    """(all words that matter, role words, subject words) of a wanted title."""
    ws = [w for w in words(title) if w not in NOISE or w in UNSHIFT]
    ws = [w for w in ws if w not in ("senior", "junior")] or ws
    role = frozenset(w for w in ws if w in ROLE)
    return frozenset(ws), role, frozenset(w for w in ws if w not in ROLE)


@lru_cache(maxsize=1)
def _equal() -> list[list[frozenset]]:
    return [[frozenset(w for w in words(x) if w not in ("in", "and")) for x in g] for g in EQUAL]


def other_names(title: str) -> list[str]:
    """Other names for the same job, to search with: 'care aide' -> 'health care aide', 'personal support worker'..."""
    allw = frozenset(w for w in words(title) if w not in ("senior", "junior"))
    for raw, group in zip(EQUAL, _equal()):
        if any(g == allw for g in group):
            return [t for t, g in zip(raw, group) if g != allw]
    return []


@dataclass(frozen=True)
class Match:
    tier: str
    family: str
    wanted: str
    why: str = ""


def _groups(role) -> set[str]:
    return set().union(*[ROLE.get(r, set()) for r in role]) if role else set()


def _level_of(level: str | None) -> str:
    lv = (level or "").lower()
    if lv.startswith(("entry", "first", "new", "junior", "student", "apprent")):
        return "entry"
    if lv.startswith(("lead", "senior", "manag", "super", "exec", "direct")):
        return "lead"
    return "mid"


def _step(title_words: set[str], head: str | None, wanted_role: frozenset, wanted_words: frozenset, level: str) -> str:
    """'same', 'up' (one step above), 'far' (too high) or 'below' for this title against the wanted one."""
    top = {"director", "president", "vp", "chief", "superintendent"} & title_words or (head == "head")
    if top and not ({"director", "president", "vp", "chief", "head", "superintendent"} & wanted_words):
        return "far"
    want_groups = _groups(wanted_role)
    leads = LEAD in want_groups and not (want_groups & {SUPPORT, TECH}) or "manager" in wanted_role
    head_groups = ROLE.get(head or "", set())
    if head in ("manager", "supervisor", "foreman", "leader") or ("lead" in title_words and head == "lead"):
        if not leads:
            if head == "manager" and OFFICE in want_groups and SUPPORT not in want_groups:
                return "same" if level != "entry" else "up"
            return "up"
        return "same"
    if leads and level == "lead" and head_groups and not (head_groups & {LEAD, MANAGER, OFFICE}) and "lead" not in title_words:
        return "below"
    return "same"


def context_words(families: list[dict], pack: dict | None = None) -> set[str]:
    """Words that show a wide title is in the person's own field: subjects of their titles, the pack's job kinds."""
    out: set[str] = set()
    for f in families or []:
        for t in (f or {}).get("titles") or []:
            out |= set(_want(str(t))[2])
        out |= set(f.get("context") or [])
    for t in (pack or {}).get("covers") or []:
        out |= set(_want(str(t))[2])
    return {w for w in out if w not in WIDE and w not in NOISE}


def _excluded(title: str, phrases) -> str | None:
    t = " " + " ".join(words(title)) + " "
    for e in phrases or []:
        ew = " ".join(words(str(e)))
        if ew and f" {ew} " in t:
            return str(e)
    return None


def check(title: str, families: list[dict], *, pack: dict | None = None, level: str | None = None,
          text: str = "") -> tuple[Match | None, str]:
    """(match or None, reason it was refused). `text` is the posting's description or employer, used only to
    see whether a wide title belongs to the person's field."""
    if not families:
        return Match("exact", "", "", ""), ""
    title = str(title or "")
    have = set(words(title))
    if not have:
        return None, "title not in English letters"
    lv = _level_of(level)
    parts = [set(words(p)) for p in _parts(title)] or [have]
    head = _head(title)
    ctx = context_words(families, pack)
    head_part = next((p for p in parts if head in p), have) if head else have
    best: Match | None = None
    refused = ""

    def foreign(allw) -> set[str]:
        """Words in the main part of the title that name some other field."""
        return {w for w in head_part - allw if w not in NOISE and w not in ROLE and w not in RANK_UP | RANK_DOWN and not w.isdigit()} - ctx

    def field(allw) -> str:
        """For a wide title ("shift supervisor"): 'yes' when it is in the person's field, 'no' for another field, 'unsure'."""
        role = {w for w in allw if w in ROLE}
        if allw - role - WIDE - UNSHIFT or role - ANY_FIELD or not ctx or not allw & (WIDE | UNSHIFT) or role & {"associate", "worker", "clerk"}:
            return "yes"
        if foreign(allw):
            return "no"
        return "yes" if (have | set(words(text[:3000]))) & ctx else "unsure"

    def offer(m: Match):
        nonlocal best
        if best is None or TIER_ORDER[m.tier] < TIER_ORDER[best.tier]:
            best = m

    for fam in families:
        fam = fam or {}
        name = str(fam.get("name") or "")
        ex = _excluded(title, fam.get("exclude"))
        if ex:
            refused = refused or f"you left out '{ex}'"
            continue
        for want in fam.get("titles") or []:
            want = str(want)
            allw, role, subject = _want(want)
            if not allw:
                continue
            step = _step(have, head, role, allw, lv)
            real = subject - WIDE
            if _has(allw, have):
                if step in ("far", "below"):
                    refused = refused or ("a level above" if step == "far" else "a level below")
                    continue
                fits = field(allw)
                if fits == "no":
                    refused = refused or "another field"
                    continue
                if fits == "unsure":
                    offer(Match("stretch", name, want, "wide title, field not clear"))
                    continue
                if len(real) > 1 and not any(_has(real, p) for p in parts):
                    offer(Match("stretch", name, want, "subject words apart"))
                    continue
                offer(Match("stretch" if step == "up" else "exact", name, want, "one step up" if step == "up" else ""))
                continue
            for group in _equal():
                if not any(g == allw or (g <= allw and len(g) >= 2) for g in group):
                    continue
                hit = next((g for g in group if _has(g, have) and (len(g) > 1 or len(have) < 4 or any(_has(g, p) for p in parts))), None)
                if hit:
                    if step in ("far", "below"):
                        refused = refused or ("a level above" if step == "far" else "a level below")
                    elif field(hit) != "yes":
                        refused = refused or "another field"
                        if field(hit) == "unsure":
                            offer(Match("stretch", name, want, "wide title, field not clear"))
                    else:
                        offer(Match("stretch" if step == "up" else "close", name, want, "one step up" if step == "up" else "same work, other name"))
                    break
            if real and _has(real, have) and head:
                if step in ("far", "below"):
                    refused = refused or ("a level above" if step == "far" else "a level below")
                elif step == "up":
                    offer(Match("stretch", name, want, "one step up"))
                elif _groups({head}) & _groups(role):
                    offer(Match("close", name, want, "same subject, similar role"))
            elif len(real) >= 2 and head in role and step == "same":
                others = {w for w in have - allw if w not in NOISE and w not in ROLE and w not in RANK_UP | RANK_DOWN and not w.isdigit()} - ctx
                if (real & have) - THIN and not others:
                    offer(Match("stretch", name, want, "part of the subject"))
    if best and best.tier == "exact":
        # "Support Services Worker (Cleaner)": the title goes on to name a different job
        known = set().union(*[_want(str(t))[0] | set().union(*[set(words(o)) for o in other_names(str(t))] or [set()])
                              for f in families for t in (f or {}).get("titles") or []] or [set()])
        other = [w for p in parts[1:] if len(p) == 1 for w in p if w in ROLE and w not in ANY_FIELD and w not in known]
        if other:
            return Match("stretch", best.family, best.wanted, f"also names another job ({other[0]})"), ""
        return best, ""
    # sister titles from the profession pack
    for pf in (pack or {}).get("title_families") or []:
        titles = [str(t) for t in pf.get("titles") or []]
        # Their own family when it lists one of their titles. A wider title in it ("Marketing Specialist" for someone
        # who does marketing operations) is still only a stretch.
        mine = any(_want(str(w))[0] <= _want(t)[0] for f in families for w in f.get("titles") or [] for t in titles)
        for t in titles:
            allw, role, subject = _want(t)
            if not _has(allw, have):
                continue
            step = _step(have, head, role, allw, lv)
            if step in ("far", "below") or (lv == "entry" and ROLE.get(head or "", set()) == {OFFICE, LEAD, MANAGER}):
                continue
            if foreign(allw) and (not mine or (not subject - WIDE and not role - ANY_FIELD)):
                continue
            if lv == "lead" and not ({LEAD, MANAGER} & _groups({head} if head else set())):
                continue
            wider = any(allw < _want(str(w))[0] for f in families for w in f.get("titles") or [])
            offer(Match("close" if mine and step == "same" and not wider else "stretch", str(pf.get("name") or ""), t, "related work in your field"))
    if best:
        px = _excluded(title, [e for e in (pack or {}).get("exclude_titles") or []
                               if not any(set(words(str(e))) <= set(words(w)) for f in families for w in f.get("titles") or [])])
        if px:
            return None, f"another job ({px})"
        return best, ""
    return None, refused or "title does not fit"


def match(title: str, families: list[dict], **kw) -> Match | None:
    return check(title, families, **kw)[0]
