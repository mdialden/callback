"""What Callback can search, and which sources fit which country.

SOURCES      every named source: group, countries, key needed, whether it takes a search term
PORTALS      public-sector boards we can read automatically, by country and region
BY_HAND      good places with no public feed: the person checks them (shown as links in the report)
channels_for(countries, modes, ...) -> a channels block for search.yaml

A country pack may carry its own `sources:` block (same shape as a search.yaml `channels:` block); when it
does, it is used before these defaults.
"""
from __future__ import annotations

ANY = None

SOURCES: dict[str, dict] = {
    # general boards through python-jobspy (optional install)
    "indeed": {"group": "general_boards", "via": "jobspy", "countries": ANY, "term": True},
    "linkedin": {"group": "general_boards", "via": "jobspy", "countries": ANY, "term": True},
    "glassdoor": {"group": "general_boards", "via": "jobspy", "countries": ["US", "CA", "GB", "AU", "IE", "NZ", "IN", "DE", "FR"], "term": True},
    "ziprecruiter": {"group": "general_boards", "via": "jobspy", "countries": ["US", "CA"], "term": True},
    "google": {"group": "general_boards", "via": "jobspy", "countries": ANY, "term": True},
    "bayt": {"group": "general_boards", "via": "jobspy", "countries": ["AE", "SA", "QA", "KW", "BH", "OM", "EG", "JO", "LB"], "term": True},
    "naukri": {"group": "general_boards", "via": "jobspy", "countries": ["IN"], "term": True},
    # aggregators with free keys
    "adzuna": {"group": "general_boards", "via": "boards", "countries": ["US", "CA", "GB", "AU", "NZ", "IE", "DE", "FR", "IN",
                                                                         "SG", "ZA", "NL", "PL", "IT", "ES", "AT", "BE", "BR", "CH", "MX"],
               "term": True, "key": ["ADZUNA_APP_ID", "ADZUNA_APP_KEY"]},
    "jooble": {"group": "general_boards", "via": "boards", "countries": ANY, "term": True, "key": ["JOOBLE_API_KEY"]},
    # government job banks
    "usajobs": {"group": "government_banks", "via": "boards", "countries": ["US"], "term": True, "key": ["USAJOBS_API_KEY", "USAJOBS_EMAIL"]},
    "jobbank": {"group": "government_banks", "via": "boards", "countries": ["CA"], "term": True},
    "findajob": {"group": "government_banks", "via": "boards", "countries": ["GB"], "term": True},
    "nhsjobs": {"group": "government_banks", "via": "boards", "countries": ["GB"], "term": True, "fields": ["health"]},
    # remote boards
    "remotive": {"group": "remote_boards", "via": "boards", "countries": ANY, "term": True},
    "remoteok": {"group": "remote_boards", "via": "boards", "countries": ANY, "term": False},
    "weworkremotely": {"group": "remote_boards", "via": "boards", "countries": ANY, "term": False},
    "himalayas": {"group": "remote_boards", "via": "boards", "countries": ANY, "term": True},
    "jobicy": {"group": "remote_boards", "via": "boards", "countries": ANY, "term": True},
    "arbeitnow": {"group": "remote_boards", "via": "boards", "countries": ["DE", "AT", "CH", "NL"], "term": False},
    # startup and tech boards (Wellfound applies need a Wellfound account: the person applies in their own browser)
    "wellfound": {"group": "general_boards", "via": "boards", "countries": ANY, "term": True, "fields": ["tech", "marketing", "sales", "design", "admin", "finance"]},
    "builtin": {"group": "general_boards", "via": "boards", "countries": ["US"], "term": True, "fields": ["tech", "marketing", "sales", "design", "finance"]},
    "ycjobs": {"group": "general_boards", "via": "boards", "countries": ANY, "term": True, "fields": ["tech", "marketing", "sales", "design"]},
    "superpath": {"group": "general_boards", "via": "boards", "countries": ANY, "term": False, "fields": ["marketing"]},
    # community and nonprofit
    "charityvillage": {"group": "community_and_nonprofit_boards", "via": "boards", "countries": ["CA"], "term": True},
}

# Public-sector boards that run on a system we read (pulled like any employer site).
PORTALS: dict[str, list[dict]] = {
    "US": [
        {"employer": "State of Washington", "ats": "neogov", "slug": "washington", "region": "WA"},
    ],
    "CA": [
        {"employer": "BC Public Service", "ats": "hrsmart", "slug": "bcpublicservice", "region": "BC"},
    ],
}
NEOGOV_HINT = ("Most US cities, counties, states, school districts and transit agencies post on GovernmentJobs "
               "(NEOGOV). Add each one as an employer site: its URL looks like governmentjobs.com/careers/<agency>.")

BY_HAND: dict[str, list[dict]] = {
    "US": [
        {"name": "CareerOneStop job finder", "url": "https://www.careeronestop.org/Toolkit/Jobs/find-jobs.aspx", "group": "government_banks"},
        {"name": "Apprenticeship finder", "url": "https://www.apprenticeship.gov/apprenticeship-job-finder", "group": "schools_and_apprenticeship", "fields": ["trades"]},
        {"name": "Idealist (nonprofit jobs)", "url": "https://www.idealist.org", "group": "community_and_nonprofit_boards"},
        {"name": "EdJoin (schools)", "url": "https://www.edjoin.org", "group": "public_sector_portals", "fields": ["education"]},
        {"name": "SchoolSpring (schools)", "url": "https://www.schoolspring.com", "group": "public_sector_portals", "fields": ["education"]},
        {"name": "CalCareers (California state jobs)", "url": "https://www.calcareers.ca.gov", "group": "public_sector_portals", "region": "CA-US"},
        {"name": "StateJobsNY", "url": "https://statejobs.ny.gov", "group": "public_sector_portals", "region": "NY"},
        {"name": "WorkInTexas", "url": "https://www.workintexas.com", "group": "public_sector_portals", "region": "TX"},
        {"name": "People First (Florida state jobs)", "url": "https://jobs.myflorida.com", "group": "public_sector_portals", "region": "FL"},
        {"name": "IBEW local union directory", "url": "https://www.ibew.org/local-union-directory", "group": "unions_and_dispatch", "fields": ["trades"]},
        {"name": "PeopleReady (day labour, events, warehouse)", "url": "https://www.peopleready.com", "group": "agencies", "fields": ["warehouse", "trades", "retail"]},
    ],
    "CA": [
        {"name": "GC Jobs (federal public service)", "url": "https://emploisfp-psjobs.cfp-psc.gc.ca", "group": "public_sector_portals"},
        {"name": "Ontario Public Service", "url": "https://www.gojobs.gov.on.ca", "group": "public_sector_portals", "region": "ON"},
        {"name": "Alberta Public Service", "url": "https://jobs.alberta.ca", "group": "public_sector_portals", "region": "AB"},
        {"name": "Make a Future (BC schools)", "url": "https://www.makeafuture.ca", "group": "public_sector_portals", "region": "BC", "fields": ["education"]},
        {"name": "Apply to Education", "url": "https://www.applytoeducation.com", "group": "public_sector_portals", "fields": ["education"]},
        {"name": "Red Seal trades", "url": "https://www.red-seal.ca", "group": "schools_and_apprenticeship", "fields": ["trades"]},
        {"name": "SkilledTradesBC", "url": "https://skilledtradesbc.ca", "group": "schools_and_apprenticeship", "region": "BC", "fields": ["trades"]},
        {"name": "Settlement.org (newcomer services)", "url": "https://settlement.org", "group": "newcomer_services", "region": "ON"},
    ],
    "GB": [
        {"name": "Civil Service Jobs", "url": "https://www.civilservicejobs.service.gov.uk", "group": "public_sector_portals"},
        {"name": "Find an apprenticeship", "url": "https://www.findapprenticeship.service.gov.uk", "group": "schools_and_apprenticeship"},
        {"name": "Teaching Vacancies", "url": "https://teaching-vacancies.service.gov.uk", "group": "public_sector_portals", "fields": ["education"]},
        {"name": "myjobscotland (Scottish councils)", "url": "https://www.myjobscotland.gov.uk", "group": "public_sector_portals", "region": "SCT"},
        {"name": "LGJobs (English councils)", "url": "https://www.lgjobs.com", "group": "public_sector_portals"},
        {"name": "CharityJob", "url": "https://www.charityjob.co.uk", "group": "community_and_nonprofit_boards"},
    ],
    "AU": [
        {"name": "APS Jobs (federal public service)", "url": "https://www.apsjobs.gov.au", "group": "public_sector_portals"},
        {"name": "Workforce Australia job search", "url": "https://www.workforceaustralia.gov.au/individuals/jobs/search", "group": "government_banks"},
        {"name": "I work for NSW", "url": "https://iworkfor.nsw.gov.au", "group": "public_sector_portals", "region": "NSW"},
        {"name": "Careers Victoria", "url": "https://careers.vic.gov.au", "group": "public_sector_portals", "region": "VIC"},
        {"name": "Smart Jobs Queensland", "url": "https://smartjobs.qld.gov.au", "group": "public_sector_portals", "region": "QLD"},
        {"name": "Australian Apprenticeships", "url": "https://www.australianapprenticeships.gov.au", "group": "schools_and_apprenticeship"},
        {"name": "SEEK", "url": "https://www.seek.com.au", "group": "general_boards"},
        {"name": "Ethical Jobs (community sector)", "url": "https://www.ethicaljobs.com.au", "group": "community_and_nonprofit_boards"},
    ],
    "*": [
        {"name": "Handshake (students and new grads; sign-in only, no public feed)", "url": "https://joinhandshake.com", "group": "schools_and_apprenticeship"},
        {"name": "Work at a Startup (Y Combinator; sign-in to see roles)", "url": "https://www.workatastartup.com", "group": "general_boards", "fields": ["tech", "marketing", "sales"]},
        {"name": "Remote Rocketship (refuses automated readers)", "url": "https://www.remoterocketship.com", "group": "remote_boards"},
        {"name": "Randstad", "url": "https://www.randstad.com", "group": "agencies"},
        {"name": "Adecco", "url": "https://www.adecco.com", "group": "agencies"},
        {"name": "ManpowerGroup", "url": "https://www.manpowergroup.com", "group": "agencies"},
        {"name": "Robert Half (office, finance, admin)", "url": "https://www.roberthalf.com", "group": "agencies", "fields": ["admin", "finance"]},
        {"name": "Kelly Services", "url": "https://www.kellyservices.com", "group": "agencies"},
        {"name": "Express Employment Professionals", "url": "https://www.expresspros.com", "group": "agencies"},
        {"name": "Hays", "url": "https://www.hays.com", "group": "agencies"},
    ],
}

COUNTRY_DEFAULTS: dict[str, dict] = {
    "US": {"general_boards": ["indeed", "linkedin", "google", "ziprecruiter", "adzuna"], "government_banks": ["usajobs"]},
    "CA": {"general_boards": ["indeed", "linkedin", "google", "adzuna"], "government_banks": ["jobbank"],
           "community_and_nonprofit_boards": ["charityvillage"]},
    "GB": {"general_boards": ["indeed", "linkedin", "google", "adzuna"], "government_banks": ["findajob", "nhsjobs"]},
    "AU": {"general_boards": ["indeed", "linkedin", "google", "adzuna"]},
    "*": {"general_boards": ["indeed", "linkedin", "google", "jooble"]},
}
REMOTE_DEFAULT = ["remotive", "remoteok", "weworkremotely", "himalayas", "jobicy"]


def norm_cc(c) -> str:
    s = str(c or "").strip().upper()
    return {"UK": "GB", "USA": "US", "CANADA": "CA", "UNITED STATES": "US", "UNITED KINGDOM": "GB",
            "AUSTRALIA": "AU"}.get(s, s[:2])


def source_fits(name: str, country: str | None) -> bool:
    spec = SOURCES.get(name)
    if not spec:
        return False
    return spec["countries"] is ANY or not country or norm_cc(country) in spec["countries"]


def _fits_field(item: dict, fields: list[str]) -> bool:
    want = item.get("fields")
    return not want or not fields or any(f in fields for f in want)


def _fits_region(item: dict, regions: list[str]) -> bool:
    r = item.get("region")
    return not r or not regions or r.upper() in [x.upper() for x in regions]


def by_hand(countries: list[str], fields: list[str] | None = None, regions: list[str] | None = None,
            groups: list[str] | None = None) -> list[dict]:
    out = []
    for cc in [norm_cc(c) for c in countries] + ["*"]:
        for item in BY_HAND.get(cc, []):
            if _fits_field(item, fields or []) and _fits_region(item, regions or []) and (not groups or item["group"] in groups):
                out.append(dict(item, country=cc if cc != "*" else None))
    return out


def portals(countries: list[str], regions: list[str] | None = None) -> list[dict]:
    out = []
    for cc in [norm_cc(c) for c in countries]:
        for p in PORTALS.get(cc, []):
            if _fits_region(p, regions or []):
                out.append(dict(p))
    return out


def channels_for(countries: list[str], modes: list[str] | None = None, *, regions: list[str] | None = None,
                 fields: list[str] | None = None, country_packs: dict | None = None) -> dict:
    """A channels block for search.yaml from where the person can work and how."""
    ch: dict[str, list] = {}

    def add(group: str, items):
        lst = ch.setdefault(group, [])
        for it in items:
            if it not in lst:
                lst.append(it)
    ccs = [norm_cc(c) for c in countries if c] or ["*"]
    for cc in ccs:
        pack = ((country_packs or {}).get(cc) or {}).get("sources")
        base = pack if isinstance(pack, dict) and pack else COUNTRY_DEFAULTS.get(cc, COUNTRY_DEFAULTS["*"])
        for group, items in base.items():
            add(group, [i for i in items if not isinstance(i, str) or i not in SOURCES or source_fits(i, cc)])
    if fields and "health" not in fields and "healthcare" not in fields:
        ch["government_banks"] = [n for n in ch.get("government_banks", []) if "health" not in SOURCES.get(n, {}).get("fields", [])]
    for name in STARTUP_BOARDS:
        if fields and any(f in fields for f in SOURCES[name]["fields"]) and any(source_fits(name, cc) for cc in ccs):
            add("general_boards", [name])
    if any(str(m).lower() == "remote" for m in modes or []):
        add("remote_boards", REMOTE_DEFAULT)
    add("public_sector_portals", portals(ccs, regions))
    return ch


# Profession pack id -> the field words used by `fields` filters above.
PACK_FIELDS = {"healthcare-lab": ["health"], "care-aide": ["health"], "childcare": ["education"],
               "trades": ["trades"], "manufacturing": ["trades", "warehouse"], "cleaning-facilities": ["trades"],
               "education": ["education"], "warehouse-logistics": ["warehouse"], "transport-driving": ["warehouse"],
               "retail-hospitality": ["retail"], "retail": ["retail"], "hospitality": ["retail"],
               "customer-service": ["retail", "admin"], "admin": ["admin"], "finance-accounting": ["finance", "admin"],
               "public-sector": ["public"], "security": ["retail"], "first-job": ["retail", "warehouse"],
               "newcomer": [], "creative": ["design", "marketing"], "software": ["tech"], "marketing-ops": ["marketing"]}
STARTUP_BOARDS = ("wellfound", "builtin", "ycjobs", "superpath")  # added for the fields they list


def fields_for_packs(pack_ids: list[str]) -> list[str]:
    out: list[str] = []
    for p in pack_ids or []:
        for f in PACK_FIELDS.get(p, []):
            if f not in out:
                out.append(f)
    return out
