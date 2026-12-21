"""The three questions a search needs: what work, where, and on-site, hybrid or remote.

    callback essentials --work "phlebotomist; lab assistant" --place "Denver, CO" --mode hybrid --mode remote
    callback essentials            # asks the three questions in the terminal

Writes the same files the setup interview does (me/answers.yaml and me/search.yaml), keeps their comments, and says back
exactly what it understood. A country is only taken from what the person said. When a place could be in more than one
country, it asks.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

from . import paths, yamledit

QUESTIONS = [
    ("work", "What kind of work are you looking for? Use your own words. You can name more than one."),
    ("place", "Where do you want to work? Name the city and the state, province or country."),
    ("mode", "On-site, hybrid, remote, or any of them?"),
]
COUNTRIES = {
    "US": "United States", "CA": "Canada", "GB": "United Kingdom", "AU": "Australia", "NZ": "New Zealand", "IE": "Ireland",
    "IN": "India", "PK": "Pakistan", "BD": "Bangladesh", "LK": "Sri Lanka", "PH": "Philippines", "SG": "Singapore", "MY": "Malaysia",
    "ID": "Indonesia", "TH": "Thailand", "VN": "Vietnam", "JP": "Japan", "KR": "South Korea", "CN": "China", "HK": "Hong Kong",
    "TW": "Taiwan", "AE": "United Arab Emirates", "SA": "Saudi Arabia", "QA": "Qatar", "KW": "Kuwait", "BH": "Bahrain", "OM": "Oman",
    "IQ": "Iraq", "JO": "Jordan", "LB": "Lebanon", "EG": "Egypt", "TR": "Turkey", "IL": "Israel", "MA": "Morocco", "TN": "Tunisia",
    "ZA": "South Africa", "NG": "Nigeria", "KE": "Kenya", "GH": "Ghana", "ET": "Ethiopia", "UG": "Uganda", "DE": "Germany",
    "FR": "France", "ES": "Spain", "PT": "Portugal", "IT": "Italy", "NL": "Netherlands", "BE": "Belgium", "LU": "Luxembourg",
    "CH": "Switzerland", "AT": "Austria", "DK": "Denmark", "SE": "Sweden", "NO": "Norway", "FI": "Finland", "IS": "Iceland",
    "PL": "Poland", "CZ": "Czechia", "SK": "Slovakia", "HU": "Hungary", "RO": "Romania", "BG": "Bulgaria", "GR": "Greece",
    "HR": "Croatia", "RS": "Serbia", "UA": "Ukraine", "LT": "Lithuania", "LV": "Latvia", "EE": "Estonia", "MX": "Mexico",
    "BR": "Brazil", "AR": "Argentina", "CL": "Chile", "CO": "Colombia", "PE": "Peru", "CR": "Costa Rica", "JM": "Jamaica",
    "TT": "Trinidad and Tobago", "DO": "Dominican Republic", "MT": "Malta", "CY": "Cyprus", "SI": "Slovenia",
}
ALIASES = {"usa": "US", "u.s.a.": "US", "u.s.": "US", "us": "US", "america": "US", "united states of america": "US", "uk": "GB", "u.k.": "GB",
           "great britain": "GB", "britain": "GB", "england": "GB", "scotland": "GB", "wales": "GB", "northern ireland": "GB",
           "uae": "AE", "holland": "NL", "czech republic": "CZ", "korea": "KR", "republic of ireland": "IE", "türkiye": "TR"}
STATES = dict(zip(
    ("alabama alaska arizona arkansas california colorado connecticut delaware florida georgia hawaii idaho illinois indiana iowa kansas "
     "kentucky louisiana maine maryland massachusetts michigan minnesota mississippi missouri montana nebraska nevada new_hampshire "
     "new_jersey new_mexico new_york north_carolina north_dakota ohio oklahoma oregon pennsylvania rhode_island south_carolina "
     "south_dakota tennessee texas utah vermont virginia washington west_virginia wisconsin wyoming").replace("_", "~").split(),
    ("AL AK AZ AR CA CO CT DE FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH OK OR PA RI SC SD "
     "TN TX UT VT VA WA WV WI WY").split()))
STATES = {k.replace("~", " "): v for k, v in STATES.items()} | {"district of columbia": "DC", "washington dc": "DC", "washington d.c.": "DC"}
PROVINCES = {"british columbia": "BC", "alberta": "AB", "saskatchewan": "SK", "manitoba": "MB", "ontario": "ON", "quebec": "QC",
             "québec": "QC", "new brunswick": "NB", "nova scotia": "NS", "prince edward island": "PE", "newfoundland and labrador": "NL",
             "newfoundland": "NL", "yukon": "YT", "northwest territories": "NT", "nunavut": "NU"}
AU_STATES = {"new south wales": "NSW", "victoria": "VIC", "queensland": "QLD", "western australia": "WA", "south australia": "SA",
             "tasmania": "TAS", "australian capital territory": "ACT", "northern territory": "NT"}
US_CODES, CA_CODES, AU_CODES = set(STATES.values()), set(PROVINCES.values()), {"NSW", "VIC", "QLD", "TAS", "ACT"}
# Codes that are both a US state and something else: the city settles it, or we ask.
CA_CITIES = {"toronto", "vancouver", "ottawa", "montreal", "montréal", "calgary", "edmonton", "winnipeg", "mississauga", "brampton",
             "hamilton", "surrey", "burnaby", "halifax", "victoria", "regina", "saskatoon", "kitchener", "markham", "vaughan", "laval",
             "quebec city", "quebec", "kelowna", "abbotsford", "windsor", "richmond", "london"}
AU_CITIES = {"perth", "fremantle", "bunbury", "mandurah", "joondalup", "albany"}
MODES = [("remote", r"remote|from home|wfh|anywhere"), ("hybrid", r"hybrid"), ("onsite", r"on.?site|in.?person|in the office")]
ANY = r"\b(any|all|either|both|mix|don'?t mind|no preference|whatever|everything)\b"


def country_code(text: str) -> str | None:
    """A country the person named, or None. Never a guess."""
    t = re.sub(r"\s+", " ", (text or "").strip()).strip(".,")
    if t.upper() in COUNTRIES and len(t) == 2:
        return t.upper()
    low = re.sub(r"^the ", "", t.lower())
    return ALIASES.get(low) or next((c for c, n in COUNTRIES.items() if n.lower() == low), None)


def read_place(text: str, country: str | None = None) -> dict:
    """{'label', 'country' or None, 'ask'}: 'Denver, Colorado' -> Denver, CO in the US. ask is a question when unsure."""
    raw = re.sub(r"\s+", " ", (text or "").strip()).strip(" .,")
    if raw.islower():
        raw = re.sub(r"[^\W\d_][^\s,-]*", lambda m: m.group(0).upper() if len(m.group(0)) == 2 and "," in raw[: m.start()] else m.group(0).capitalize(), raw)
    bits = [b.strip() for b in raw.split(",") if b.strip()]
    if not bits:
        return {"label": "", "country": None, "ask": QUESTIONS[1][1]}
    found = country
    whole = country_code(raw) if len(raw) > 2 else None
    if whole:
        return {"label": COUNTRIES[whole], "country": whole, "ask": ""}
    if len(bits) > 1 and len(bits[-1]) > 2 and country_code(bits[-1]):
        found = country_code(bits.pop())
    region, label = bits[-1], ", ".join(bits)
    low, up = region.lower(), region.upper()
    if len(bits) == 1:  # "Denver Colorado", "Leeds UK", "Ontario"
        for names, cc in ((STATES, "US"), (PROVINCES, "CA"), (AU_STATES, "AU")):
            for name in sorted(names, key=len, reverse=True):
                if low == name and not (name in ("victoria", "washington", "georgia") and not found):
                    return {"label": region, "country": found or cc, "ask": ""}
                if low.endswith(" " + name) and found in (None, cc):
                    return {"label": f"{region[: -len(name) - 1].strip(' ,')}, {names[name]}", "country": cc, "ask": ""}
        m = re.match(r"^(.*\S)\s+(\S+)$", region)
        if m and not found and (country_code(m.group(2)) and (len(m.group(2)) > 2 or m.group(2).lower() in ("uk", "us"))):
            return {"label": m.group(1), "country": country_code(m.group(2)), "ask": ""}
        if m and re.fullmatch(r"[A-Z]{2,3}", m.group(2)):
            return read_place(f"{m.group(1)}, {m.group(2)}", country)
        if not found:
            return {"label": label, "country": None, "ask": f"Which state, province or country is {label} in?"}
        return {"label": label, "country": found, "ask": ""}
    city = bits[0].lower()
    guesses = []
    if low in STATES or up in US_CODES:
        guesses.append(("US", STATES.get(low, up)))
    if low in PROVINCES or up in CA_CODES:
        guesses.append(("CA", PROVINCES.get(low, up)))
    if low in AU_STATES or up in AU_CODES or up in ("WA", "NT", "SA") and city in AU_CITIES | {"darwin", "adelaide"}:
        guesses.append(("AU", AU_STATES.get(low, up)))
    if len(region) == 2 and up == "CA" and city in CA_CITIES:
        guesses.append(("CA", ""))
    if found:
        guesses = [g for g in guesses if g[0] == found]
    if len(guesses) == 1:
        cc, code = guesses[0]
        return {"label": ", ".join(bits[:-1] + ([code] if code else [])), "country": cc, "ask": ""}
    if not found and not guesses and country_code(region):
        return {"label": ", ".join(bits[:-1]), "country": country_code(region), "ask": ""}
    if not found:
        return {"label": label, "country": None, "ask": f"Which state, province or country is {label} in?"}
    return {"label": label, "country": found, "ask": ""}


def read_modes(values: list[str]) -> list[str]:
    text = " ".join(values or []).lower()
    got = [m for m, rx in MODES if re.search(rx, text)]
    if re.search(ANY, text) and len(got) < 2:
        got = ["onsite", "hybrid", "remote"]
    return [m for m in ("onsite", "hybrid", "remote") if m in got]


def split_work(values: list[str]) -> list[str]:
    out: list[str] = []
    for v in values or []:
        for w in re.split(r"\s*(?:;|\n)\s*", str(v)):
            w = re.sub(r"\s+", " ", w).strip(" .,")
            if w and w.lower() not in [o.lower() for o in out]:
                out.append(w)
    return out


GENERAL_PACKS = {"first-job", "newcomer", "public-sector"}


def guess_pack(work: list[str]) -> list[str]:
    """The profession pack whose job titles contain the person's own words, only when one clearly wins."""
    from .profile import list_packs, load_pack
    from .sources.families import split_words, tokens
    votes: dict[str, float] = {}
    for w in split_words(work):
        want = tokens(w)
        if not want:
            continue
        for pid in list_packs():
            if pid in GENERAL_PACKS:
                continue
            pk = load_pack(pid)
            hits = sum(1 for f in pk.get("title_families") or [] for t in (f or {}).get("titles") or [] if want <= tokens(str(t)))
            hits += sum(1 for c in pk.get("covers") or [] if want <= tokens(str(c)))
            if hits:
                votes[pid] = votes.get(pid, 0) + 1 + min(hits, 5) / 10
    best = sorted(votes.items(), key=lambda kv: -kv[1])
    if not best or (len(best) > 1 and best[0][1] - best[1][1] < 0.1):
        return []
    return [best[0][0]]


def understand(work: list[str], places: list[str], modes: list[str], country: str = "") -> dict:
    """Read the answers. {'ok', 'ask': [questions], 'work', 'places': [{label, country}], 'modes'}"""
    ask: list[dict] = []
    w = split_work(work)
    if not w:
        ask.append({"field": "work", "question": QUESTIONS[0][1]})
    cc = country_code(country) if country else None
    pl = []
    texts = [p for v in places or [] for p in re.split(r"\s*;\s*|\s+or\s+", str(v)) if p.strip()]
    if country and not cc:  # "Colorado" or "Ontario" says it just as well
        texts = [t if read_place(t)["country"] else f"{t}, {country}" for t in texts]
        if not texts or any(read_place(t)["ask"] for t in texts):
            ask.append({"field": "country", "question": f"Which country is that? \"{country}\" is not one I know."})
    for t in texts:
        r = read_place(t, cc)
        if r["ask"] and not country:
            ask.append({"field": "country", "question": r["ask"]})
        pl.append({"label": r["label"], "country": r["country"]})
    if not texts:
        if cc:
            pl.append({"label": COUNTRIES[cc], "country": cc})
        else:
            ask.append({"field": "place", "question": QUESTIONS[1][1]})
    m = read_modes(modes)
    if not m:
        ask.append({"field": "mode", "question": QUESTIONS[2][1]})
    return {"ok": not ask, "ask": ask, "work": w, "places": pl, "modes": m}


def save(got: dict, pack: list[str] | None = None, level: str = "") -> list[str]:
    """Write me/answers.yaml and me/search.yaml. Returns the files written."""
    from . import yamlite
    ans, sea = paths.me("answers.yaml"), paths.me("search.yaml")
    countries = list(dict.fromkeys(p["country"] for p in got["places"]))
    cities = [p["label"] for p in got["places"]]
    old = yamlite.load_file(ans)
    changes: dict[tuple, object] = {
        ("goal", "target_work"): "; ".join(got["work"]),
        ("places", "countries"): countries,
        ("places", "regions_cities"): cities,
        ("places", "modes"): got["modes"],
    }
    if pack:
        changes[("field", "pack")] = pack[0] if len(pack) == 1 else pack
    if level:
        changes[("preferences", "guidance_level")] = level
    for lvl in ("L1", "L2"):  # the yes to installing covers keeping files here and reading job sites
        if (old.get("permissions") or {}).get(lvl) in (None, ""):
            changes[("permissions", lvl)] = "yes"
    yamledit.update(ans, changes)
    yamledit.update(sea, {
        ("places",): [{"label": p["label"], "center": p["label"], "country": p["country"], "modes": got["modes"]} for p in got["places"]],
        ("remote",): {"allowed": "remote" in got["modes"], "countries": countries, "states_or_provinces": []},
    })
    return [str(ans), str(sea)]


def check(prof) -> tuple[bool, str, list[dict]]:
    """Can a search really be built from what is saved? (ok, evidence, questions still open)"""
    a = prof.answers
    pl = a.get("places") or {}
    work = (a.get("goal") or {}).get("target_work")
    fams = [t for f in (prof.search or {}).get("families") or [] for t in (f or {}).get("titles") or [] if t]
    ask = []
    if not work and not fams:
        ask.append({"field": "work", "question": QUESTIONS[0][1]})
    if not pl.get("countries") or not (pl.get("regions_cities") or pl.get("cities")):
        ask.append({"field": "place", "question": QUESTIONS[1][1]})
    if not pl.get("modes"):
        ask.append({"field": "mode", "question": QUESTIONS[2][1]})
    if ask:
        return False, "", ask
    from .cli import search_config
    cfg = search_config(prof)
    titles = [t for f in cfg.get("families") or [] for t in f.get("titles") or [] if f.get("tier", "core") == "core"]
    boards = [b for k in ("general_boards", "government_banks", "remote_boards", "community_and_nonprofit_boards", "employer_sites")
              for b in (cfg.get("channels") or {}).get(k) or []]
    if not titles or not boards:
        return False, "", [{"field": "work", "question": QUESTIONS[0][1]}]
    where = ", ".join(map(str, pl.get("regions_cities") or pl.get("cities")))
    return True, f"{work if isinstance(work, str) else ', '.join(work or fams[:3])} in {where} ({', '.join(map(str, pl['modes']))}); {len(boards)} job sites to read", []


def show(got: dict, pack: list[str]) -> str:
    where = "; ".join(p["label"] + ("" if p["label"] == COUNTRIES.get(p["country"]) else f", {COUNTRIES.get(p['country'], p['country'])}")
                      for p in got["places"])
    word = {"onsite": "on-site", "hybrid": "hybrid", "remote": "remote"}
    lines = ["This is what I wrote down:", f"- Work: {'; '.join(got['work'])}", f"- Place: {where}",
             f"- Type: {', '.join(word[m] for m in got['modes'])}"]
    if pack:
        from .profile import load_pack
        lines.append(f"- Field: {load_pack(pack[0]).get('name') or pack[0]}")
    return "\n".join(lines + ["If anything is wrong, run callback essentials again."])


def ask_in_terminal(ask=input, out=print) -> dict | None:
    """The three questions, one at a time. None when the person stops."""
    try:
        work, place, mode, country = "", "", "", ""
        while not split_work([work]):
            work = ask(f"1 of 3. {QUESTIONS[0][1]}\n> ")
        got = {}
        while True:
            place = ask(f"\n2 of 3. {QUESTIONS[1][1]}\n> ")
            got = understand([work], [place], ["any"], country)
            if place.strip() and not got["ok"]:
                country = ask(f"{got['ask'][0]['question']}\n> ")
                got = understand([work], [place], ["any"], country)
            if got["ok"]:
                break
            out("I did not recognize that. Please write the full name of the country.")
            country = ""
        while not read_modes([mode]):
            mode = ask(f"\n3 of 3. {QUESTIONS[2][1]}\n> ")
        return understand([work], [place], [mode], country)
    except (EOFError, KeyboardInterrupt):
        out("\nStopped. Nothing was saved. Run callback essentials when you are ready.")
        return None


def command(a, out=print) -> int:
    if not paths.me("answers.yaml").is_file():
        import subprocess
        subprocess.run([sys.executable, str(paths.ROOT / "scripts" / "init_me.py")], cwd=paths.ROOT, stdout=subprocess.DEVNULL)
    given = a.work or a.place or a.mode or a.country
    if not given and not a.json and sys.stdin is not None and sys.stdin.isatty():
        got = ask_in_terminal(out=out)
        if got is None:
            return 1
    else:
        got = understand(a.work, a.place, a.mode, a.country or "")
    if not got["ok"]:
        if a.json:
            out(json.dumps({"saved": False, "ask": got["ask"]}, indent=1, ensure_ascii=False))
        else:
            out("Not saved yet. Still needed:")
            for q in got["ask"]:
                out(f"- {q['question']}")
        return 2
    pack = [a.pack] if a.pack else guess_pack(got["work"])
    files = save(got, pack, a.level or "")
    if a.json:
        out(json.dumps({"saved": True, "files": files, "work": got["work"], "places": got["places"], "modes": got["modes"],
                        "pack": pack, "read_back": show(got, pack), "next": "callback next"}, indent=1, ensure_ascii=False))
        return 0
    out(show(got, pack))
    out(f"Saved to {Path(files[0]).parent}.")
    out("\nNext: callback next")
    return 0


def add_arguments(p) -> None:
    p.add_argument("--work", action="append", default=[], help="the work wanted, in the person's own words (repeat, or separate with ;)")
    p.add_argument("--place", action="append", default=[], help='city and state, province or country, like the person said it (repeat for more)')
    p.add_argument("--mode", action="append", default=[], help="onsite, hybrid, remote, or any (repeat for more)")
    p.add_argument("--country", help="the state, province or country, when the place alone does not say it")
    p.add_argument("--pack", help="profession pack id (default: picked from the work when one clearly fits; see: callback packs)")
    p.add_argument("--level", choices=["step_by_step", "some_help", "just_do_it"], help="how much explanation the person wants")
    p.add_argument("--json", action="store_true")
