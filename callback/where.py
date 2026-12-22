"""Where a job is, how far that is from the person, and whether a remote job is open to their country.

    find("Aurora, CO, USA", "US")               -> (39.71, -104.81) from packs/places/us.csv, or None
    km(a, b)                                    -> distance in kilometres
    remote_open(job, "US")                      -> ("open" | "closed" | "unclear", plain reason)

Town positions come from Wikidata (public domain); scripts/build_places.py rebuilds them.
A remote job counts as open only when the posting says so: a country list that has the person's country,
"worldwide", or an employer board that gives that country. When it says nothing, the answer is "unclear".
"""
from __future__ import annotations

import csv
import math
import re
from functools import lru_cache

from . import paths
from .sources.base import AU_STATES, CA_PROV, US_STATES, norm_country

FULL_REGIONS = {
    "US": dict(zip("alabama alaska arizona arkansas california colorado connecticut delaware florida georgia hawaii idaho illinois indiana iowa "
                   "kansas kentucky louisiana maine maryland massachusetts michigan minnesota mississippi missouri montana nebraska nevada "
                   "new-hampshire new-jersey new-mexico new-york north-carolina north-dakota ohio oklahoma oregon pennsylvania rhode-island "
                   "south-carolina south-dakota tennessee texas utah vermont virginia washington west-virginia wisconsin wyoming "
                   "district-of-columbia".replace("-", "~").split(),
                   "AL AK AZ AR CA CO CT DE FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH OK OR PA RI SC SD "
                   "TN TX UT VT VA WA WV WI WY DC".split())),
    "CA": dict(zip("british~columbia alberta saskatchewan manitoba ontario quebec new~brunswick nova~scotia prince~edward~island "
                   "newfoundland~and~labrador newfoundland yukon northwest~territories nunavut".split(),
                   "BC AB SK MB ON QC NB NS PE NL NL YT NT NU".split())),
    "AU": dict(zip("new~south~wales victoria queensland western~australia south~australia tasmania australian~capital~territory "
                   "northern~territory".split(), "NSW VIC QLD WA SA TAS ACT NT".split())),
}
FULL_REGIONS = {c: {k.replace("~", " "): v for k, v in d.items()} for c, d in FULL_REGIONS.items()}
CODES = {"US": US_STATES, "CA": CA_PROV, "AU": AU_STATES, "GB": {"ENG", "SCT", "WLS", "NIR"}}
FILES = {"US": "us", "CA": "ca", "GB": "gb", "AU": "au"}


def _name(s: str) -> str:
    s = re.sub(r"\b(st|saint)\b\.?", "st", (s or "").lower())
    return re.sub(r"[^a-z0-9à-ÿ]+", " ", s).strip()


@lru_cache(maxsize=8)
def _towns(cc: str) -> dict[str, list[tuple[str, float, float, int]]]:
    f = paths.ROOT / "packs" / "places" / f"{FILES.get(cc, 'none')}.csv"
    out: dict[str, list] = {}
    if f.is_file():
        with f.open(encoding="utf-8", newline="") as fh:
            for r in csv.DictReader(fh):
                out.setdefault(_name(r["name"]), []).append((r["region"], float(r["lat"]), float(r["lon"]), int(r["size"])))
    return out


def region_of(text: str, cc: str) -> str | None:
    """'Aurora, CO, USA' -> CO; 'Hamilton, Ontario' -> ON."""
    for m in re.finditer(r"(?:^|[,(\s;-])([A-Z]{2,3})(?=$|[\s,);/-])", text or ""):
        if m.group(1) in CODES.get(cc, ()):
            return m.group(1)
    low = " " + _name(text) + " "
    return next((code for name, code in FULL_REGIONS.get(cc, {}).items() if f" {name} " in low), None)


def regions_in(text: str, cc: str) -> set[str]:
    """Every state or province a place text names. Codes count first: "Kansas City, MO" is not in Kansas."""
    codes = {m for m in re.findall(r"(?<![A-Za-z])[A-Z]{2,3}(?![A-Za-z])", text or "") if m in CODES.get(cc, ())}
    one = region_of(text, cc)
    return codes or ({one} if one else set())


@lru_cache(maxsize=2000)
def region_within(at: tuple[float, float], region: str, cc: str, limit: float) -> bool:
    """Is any town of this state or province within `limit` km? Says whether an unknown town there could be near."""
    return any(r == region and km(at, (la, lo)) <= limit for hits in _towns(cc).values() for r, la, lo, _ in hits)


# "Phoenix, AZ or Tempe, AZ", "Seattle, WA; Phoenix, AZ", "Seattle, WA | Phoenix, AZ", "Seattle, WA / Phoenix, AZ"
_LIST = re.compile(r";|\||\bor\b|(?<=[\s,][A-Z]{2})\s*(?:/|&|\band\b)\s*")
_ASIDE = re.compile(r"[(\[]([^)\]]*)(?:[)\]]|$)")


def split_places(text: str) -> list[tuple[str, str]]:
    """The places a field lists, each as (main place, what stands in brackets after it). A separator inside brackets
    does not split the list."""
    text = text or ""
    masked = _ASIDE.sub(lambda m: "\0" * len(m.group(0)), text)
    cuts = [m.span() for m in _LIST.finditer(masked)]
    parts, start = [], 0
    for a, b in cuts + [(len(text), len(text))]:
        parts.append(text[start:a])
        start = b
    return [(" ".join(_ASIDE.sub(" ", p).split()).strip(" ,"), "; ".join(x.strip() for x in _ASIDE.findall(p) if x.strip()))
            for p in parts if p.strip(" ,")]


@lru_cache(maxsize=20000)
def find(text: str, cc: str | None, near: tuple[float, float] | None = None) -> tuple[float, float] | None:
    """Position of the first town named in a place text. `near` settles a tie when no region is given."""
    towns = _towns(cc or "")
    if not towns or not text:
        return None
    region = region_of(text, cc)
    bits = [b for b in re.split(r"[,;|/()]| - ", text) if b.strip()]
    for b in bits:
        n = _name(re.sub(r"\b(remote|hybrid|on-?site|greater|metro(politan)?( area)?|area|downtown|city of|region|northern suburbs|suburbs|[A-Z]{1,2}\d.*|\d{4,6}.*)\b", " ", b))
        if not n or (b.strip().upper() in CODES.get(cc, ()) and len(bits) > 1) or n in FULL_REGIONS.get(cc, {}) and n != "new york":
            continue
        for key in dict.fromkeys((n, re.sub(r"^(north|south|east|west) ", "", n), n + " city", re.sub(r" city$", "", n))):
            hits = towns.get(key)
            if hits and region and cc != "GB":
                hits = [h for h in hits if h[0] == region]
            if hits:
                if near and not region or near and cc == "GB":
                    big = max(h[3] for h in hits)
                    hits = [h for h in hits if h[3] >= big / 40]  # a hamlet does not beat a city of the same name
                    h = min(hits, key=lambda h: km((h[1], h[2]), near)) if cc == "GB" else max(hits, key=lambda h: h[3])
                else:
                    h = max(hits, key=lambda h: h[3])
                return h[1], h[2]
    return None


def km(a: tuple[float, float], b: tuple[float, float]) -> float:
    la1, lo1, la2, lo2 = map(math.radians, (*a, *b))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 12742 * math.asin(math.sqrt(h))


def radius_km(v, default: float = 40.0) -> float:
    m = re.search(r"(\d+(?:\.\d+)?)\s*(km|kilom|mi|mile)?", str(v or ""), re.I)
    if not m:
        return default
    x = float(m.group(1))
    return x * 1.609 if (m.group(2) or "").lower().startswith("mi") else x


# ---------------------------------------------------------------- remote eligibility

COUNTRIES = {}
for _line in """US:united states,united states of america,usa,u s a,u s,us,america|CA:canada|GB:united kingdom,uk,u k,great britain,england,scotland,wales,northern ireland,britain
AU:australia|NZ:new zealand|IE:ireland,republic of ireland|DE:germany,deutschland|FR:france|ES:spain|PT:portugal|IT:italy|NL:netherlands,the netherlands,holland|BE:belgium|LU:luxembourg
CH:switzerland|AT:austria|SE:sweden|NO:norway|DK:denmark|FI:finland|IS:iceland|PL:poland|CZ:czechia,czech republic|SK:slovakia|HU:hungary|RO:romania|BG:bulgaria|GR:greece|HR:croatia
SI:slovenia|RS:serbia|BA:bosnia and herzegovina,bosnia|ME:montenegro|MK:north macedonia,macedonia|AL:albania|XK:kosovo|EE:estonia|LV:latvia|LT:lithuania|UA:ukraine|BY:belarus|MD:moldova|RU:russia
TR:turkey,turkiye|CY:cyprus|MT:malta|IL:israel|AE:united arab emirates,uae,dubai|SA:saudi arabia|QA:qatar|KW:kuwait|BH:bahrain|OM:oman|JO:jordan|LB:lebanon|IQ:iraq|EG:egypt|MA:morocco|TN:tunisia|DZ:algeria
NG:nigeria|KE:kenya|GH:ghana|ZA:south africa|UG:uganda|RW:rwanda|TZ:tanzania|ET:ethiopia|SN:senegal|CM:cameroon|ZM:zambia|ZW:zimbabwe|MW:malawi|MZ:mozambique
IN:india|PK:pakistan|BD:bangladesh|LK:sri lanka|NP:nepal|PH:philippines,the philippines|ID:indonesia|MY:malaysia|SG:singapore|TH:thailand|VN:vietnam,viet nam|CN:china|HK:hong kong|TW:taiwan|JP:japan|KR:south korea,korea
KZ:kazakhstan|GE:georgia country|AM:armenia|AZ:azerbaijan|MX:mexico|BR:brazil|AR:argentina|CL:chile|CO:colombia|PE:peru|UY:uruguay|PY:paraguay|BO:bolivia|EC:ecuador|VE:venezuela|CR:costa rica|PA:panama
GT:guatemala|HN:honduras|SV:el salvador|NI:nicaragua|DO:dominican republic|JM:jamaica|TT:trinidad and tobago|PR:puerto rico|CU:cuba""".splitlines():
    for _e in _line.split("|"):
        _c, _names = _e.split(":")
        for _n2 in _names.split(","):
            COUNTRIES[_n2] = _c
_EU = set("DE FR ES PT IT NL BE LU AT SE DK FI PL CZ SK HU RO BG GR HR SI EE LV LT IE CY MT".split())
_EUROPE = _EU | set("GB CH NO IS RS BA ME MK AL XK UA MD".split())
_LATAM = set("MX BR AR CL CO PE UY PY BO EC VE CR PA GT HN SV NI DO CU PR".split())
_APAC = set("AU NZ IN PK BD LK NP PH ID MY SG TH VN CN HK TW JP KR".split())
_MENA = set("AE SA QA KW BH OM JO LB IQ EG MA TN DZ IL".split())
_AFRICA = set("NG KE GH ZA UG RW TZ ET SN CM ZM ZW MW MZ EG MA TN DZ".split())
AREAS = {"worldwide": None, "anywhere in the world": None, "anywhere": None, "global": None, "globally": None, "international": None,
         "europe": _EUROPE, "european union": _EU, "eu": _EU, "emea": _EUROPE | _MENA | _AFRICA, "latam": _LATAM, "latin america": _LATAM,
         "south america": _LATAM - {"MX"}, "americas": _LATAM | {"US", "CA"}, "the americas": _LATAM | {"US", "CA"}, "north america": {"US", "CA", "MX"},
         "northern america": {"US", "CA"}, "apac": _APAC, "asia pacific": _APAC, "asia": _APAC - {"AU", "NZ"}, "southeast asia": set("PH ID MY SG TH VN".split()),
         "northeast asia": {"JP", "KR", "TW", "HK", "CN"}, "dach": {"DE", "AT", "CH"}, "benelux": {"BE", "NL", "LU"}, "nordics": {"SE", "NO", "DK", "FI", "IS"},
         "oceania": {"AU", "NZ"}, "anz": {"AU", "NZ"}, "mena": _MENA, "middle east": _MENA, "africa": _AFRICA, "asean": set("PH ID MY SG TH VN".split()),
         "cis": {"KZ", "AM", "AZ", "BY"}, "uk and ireland": {"GB", "IE"}, "uki": {"GB", "IE"}}
WORLD = "*"
_FULL = {"US": "the United States", "CA": "Canada", "GB": "the United Kingdom", "AU": "Australia"}
_BY_LENGTH = sorted(list(COUNTRIES) + list(AREAS), key=len, reverse=True)
_NAMES_RE = re.compile(r"(?<![a-z])(" + "|".join(re.escape(n) for n in _BY_LENGTH if n not in ("us", "eu", "cis", "u s")) + r")(?![a-z])")


def country_name(cc: str) -> str:
    return _FULL.get(cc) or next((n.title() for n, c in COUNTRIES.items() if c == cc), cc)


def countries_in(text: str) -> tuple[set[str], bool]:
    """({country codes named}, worldwide?) in a short place text. Areas such as LATAM count as their countries."""
    raw = text or ""
    low = re.sub(r"[^a-zà-ÿ]+", " ", raw.lower().replace("türkiye", "turkiye"))
    found, world = set(), False
    low = low.replace("united states minor outlying islands", " ")
    for m in _NAMES_RE.finditer(low):
        n = m.group(1)
        if n in AREAS:
            if AREAS[n] is None:
                world = True
            else:
                found |= AREAS[n]
        else:
            found.add(COUNTRIES[n])
    if re.search(r"(?<![A-Za-z.])(US|U\.S\.?)(?![A-Za-z])", raw):
        found.add("US")
    if re.search(r"(?<![A-Za-z])EU(?![A-Za-z])", raw):
        found |= _EU
    return found, world


_LIMIT = re.compile(r"(?:must|need to|required to|have to|should)\s+(?:be\s+)?(?:currently\s+)?(?:based|located|resid\w+|live|living|work\w*)\s+(?:and work\w*\s+)?(?:in|within|from)\s+(?:the\s+)?([^.;\n]{2,90})"
                    r"|(?:only\s+(?:open|available)|open\s+(?:only\s+)?|(?:hiring|recruiting|accepting)[^.;\n]{0,30}\s(?:only\s+)?(?:from|in)\s|candidates?\s+(?:based|located|residing|living)\s+in|"
                    r"available\s+(?:only\s+)?(?:to|in|for))\s*(?:to\s+)?(?:candidates|applicants|people|residents)?\s*(?:who\s+(?:are\s+)?)?(?:based|located|resid\w+|living)?\s*(?:in|from|of)?\s*(?:the\s+)?([^.;\n]{2,90})", re.I)


def _limits(text: str) -> set[str]:
    out: set[str] = set()
    for m in _LIMIT.finditer(text or ""):
        found, world = countries_in(m.group(1) or m.group(2) or "")
        if not world:
            out |= found
    return out


def _list(codes) -> str:
    names = [country_name(c) for c in sorted(codes)]
    return ", ".join(names[:3]) + (f" and {len(names) - 3} more" if len(names) > 3 else "")


def remote_open(job: dict, country: str | None, region: str | None = None) -> tuple[str, str]:
    """Is this remote job open to someone in `country`? Says "unclear" when the posting does not tell."""
    cc = norm_country(country)
    if not cc:
        return "unclear", "your country is not set"
    loc, title = str(job.get("location") or ""), str(job.get("title") or "")
    listed = [str(x) for x in job.get("allowed_locations") or [] if x]
    if listed:
        found, world = countries_in(", ".join(listed))
        if cc in found or world:
            return "open", f"open to {country_name(cc)}"
        if found:
            return "closed", f"only open to {_list(found)}"
        return "closed", f"only open to {', '.join(listed[:3])}"
    tail = " ".join(re.findall(r"\(([^)]*)\)|[-|,]\s*([^-|,()]+)$", title) and [" ".join(x) for x in re.findall(r"\(([^)]*)\)|[-|,]\s*([^-|,()]+)$", title)])
    in_title = countries_in(tail)[0] | ({*_EU} if re.search(r"\bEU\b", title) else set())
    found, world = countries_in(loc)
    code = next((c for c in ("US", "CA", "AU") if region_of(re.sub(r"\b(remote|hybrid)\b", " ", loc, flags=re.I), c)), None)
    if code and not found:  # "Remote - Texas", "Remote, BC"
        found = {code}
    if in_title and cc not in in_title and not (cc in found):
        return "closed", f"title says {_list(in_title)}"
    limits = _limits(str(job.get("description") or "")[:6000])
    jc = norm_country(job.get("country"))
    if cc in found:
        if limits and cc not in limits:
            return "closed", f"the posting says it is only open to {_list(limits)}"
        if len(found) == 1 and region and cc in CODES:
            named = region_of(re.sub(r"\b(remote|hybrid)\b", " ", loc, flags=re.I), cc)
            if named and named != region:
                return "unclear", f"listed for {named}; check that it is open to {region}"
        return "open", f"open to {country_name(cc)}"
    if found:
        return "closed", f"only open to {_list(found)}"
    if limits:
        return ("open", f"open to {country_name(cc)}") if cc in limits else ("closed", f"the posting says it is only open to {_list(limits)}")
    if world:
        return "open", "open worldwide"
    if jc:
        return ("open", f"listed in {country_name(cc)}") if jc == cc else ("closed", f"listed for {country_name(jc)}")
    if cc in FILES and find(loc, cc) and re.search(r",", loc):
        return "open", f"listed in {country_name(cc)}"
    if loc and not re.fullmatch(r"\W*(remote|hybrid|work from home|wfh|home ?based|fully|100%|\W)*\W*", loc, re.I):
        return "unclear", f"place given as '{loc[:40]}'; check that it is open to {country_name(cc)}"
    return "unclear", f"the posting does not say which countries; check that it is open to {country_name(cc)}"
