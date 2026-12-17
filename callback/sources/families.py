"""Title families, and broadening the search when the market is thin.

The person's own words come first. A profession pack adds the families people in that field also use.
When the first pass finds too little, the search widens one tier at a time and reports how much each
family brought in, so the person can see what worked and drop what did not.

    fams = families_from_words(["care aide", "home support worker"], pack)
    rows, yields = broaden(cfg, run, min_kept=15)     # run(cfg) -> (rows, report), e.g. sources.run_all

Tiers:
    core  the person's words, plus spelling and common-name variants (labourer/laborer, aide/assistant)
    near  pack families that share a word with the person's words
    wide  the other pack families (never titles in the pack's exclude list)
"""
from __future__ import annotations

import re
from pathlib import Path

SEP = re.compile(r"\s*(?:,|/|;|\bor\b|\band\b|\n)\s*", re.I)
SENIORITY = re.compile(r"^(senior|sr\.?|junior|jr\.?|lead|head|chief|principal|entry[- ]level|trainee|graduate)\s+|"
                       r"\s+(i{1,3}|iv|[1-4])$", re.I)
STOP = {"and", "the", "for", "with", "of", "in", "at", "to", "a", "an", "or", "job", "jobs", "role", "work", "position",
        "full", "part", "time", "level"}
# Words that name the same job in different places or firms. Each set is swapped both ways.
SYNONYMS: list[tuple[str, ...]] = [
    ("labourer", "laborer"), ("centre", "center"), ("organisation", "organization"),
    ("journeyman", "journeyperson"), ("technician", "tech"),
    ("aide", "assistant"), ("care aide", "health care assistant", "personal support worker", "caregiver", "support worker"),
    ("nursing assistant", "nurse aide", "certified nursing assistant"),
    ("warehouse associate", "warehouse worker", "warehouse operative", "picker packer"),
    ("customer service representative", "customer service agent", "customer service advisor"),
    ("receptionist", "front desk agent", "front desk"), ("cashier", "checkout operator"),
    ("delivery driver", "courier", "driver"), ("forklift operator", "forklift driver"),
    ("administrative assistant", "office assistant", "admin assistant"),
    ("lab assistant", "laboratory assistant", "medical laboratory assistant"),
    ("teacher assistant", "teaching assistant", "education assistant", "educational assistant"),
    ("cook", "line cook", "prep cook"), ("server", "waiter", "waitress"),
    ("software engineer", "software developer"), ("marketing operations", "marketing ops"),
]


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").strip().lower()).strip(" .-")


def split_words(text_or_list) -> list[str]:
    """'warehouse or forklift work, ideally days' -> ['warehouse', 'forklift work']"""
    items = text_or_list if isinstance(text_or_list, list) else [text_or_list]
    out: list[str] = []
    for it in items:
        it = re.split(r",?\s*\b(?:ideally|preferably|especially|mainly|maybe)\b", str(it or ""), flags=re.I)[0]
        for part in SEP.split(it):
            p = _norm(part)
            p = re.sub(r"\s+(work|jobs?|roles?|positions?)$", "", p)
            if p and p not in out:
                out.append(p)
    return out


def tokens(s: str) -> set[str]:
    return {w for w in re.split(r"\W+", _norm(s)) if len(w) > 2 and w not in STOP}


def variants(title: str) -> list[str]:
    t = _norm(title)
    out = [t]
    base = SENIORITY.sub("", t).strip()
    if base and base not in out:
        out.append(base)
    for cur in list(out):
        for group in SYNONYMS:
            for word in sorted(group, key=len, reverse=True):
                if re.search(rf"\b{re.escape(word)}\b", cur):
                    for alt in group:
                        if alt != word:
                            v = re.sub(rf"\b{re.escape(word)}\b", alt, cur)
                            if v not in out:
                                out.append(v)
                    break
    return out[:8]


def families_from_words(words, pack: dict | None = None, max_titles: int = 8) -> list[dict]:
    pack = pack or {}
    excl = [_norm(x) for x in pack.get("exclude_titles") or []]
    mine = split_words(words)
    fams: list[dict] = []
    for w in mine:
        fams.append({"name": w, "titles": variants(w)[:max_titles], "exclude": list(excl), "tier": "core", "from": "you"})
    my_tokens = set().union(*[tokens(w) for w in mine]) if mine else set()
    seen = {t for f in fams for t in f["titles"]}
    near, wide = [], []
    for pf in pack.get("title_families") or []:
        titles = [_norm(t) for t in pf.get("titles") or [] if _norm(t) not in seen and not any(e and e in _norm(t) for e in excl)]
        if not titles:
            continue
        fam_tokens = set().union(*[tokens(t) for t in titles]) | tokens(pf.get("name") or "")
        tier = "near" if my_tokens & fam_tokens else "wide"
        (near if tier == "near" else wide).append({"name": _norm(pf.get("name") or titles[0]), "titles": titles[:max_titles],
                                                   "exclude": list(excl), "tier": tier, "from": "pack"})
        seen.update(titles)
    return fams + near + wide


def family_of(title: str, families: list[dict]) -> str | None:
    t = _norm(title)
    for fam in families:
        if any(e and e in t for e in fam.get("exclude") or []):
            continue
        for want in fam.get("titles") or []:
            toks = [w for w in re.split(r"\W+", want.lower()) if len(w) > 2]
            if toks and all(w in t for w in toks):
                return fam.get("name")
    return None


def attribute(rows: list[dict], families: list[dict]) -> list[dict]:
    for r in rows:
        r.setdefault("family", family_of(r.get("title", ""), families))
    return rows


def yields(rows: list[dict], families: list[dict]) -> list[dict]:
    counts: dict[str, int] = {}
    for r in rows:
        f = r.get("family") or family_of(r.get("title", ""), families)
        if f:
            counts[f] = counts.get(f, 0) + 1
    return [{"family": f["name"], "tier": f.get("tier", "core"), "from": f.get("from", "you"), "kept": counts.get(f["name"], 0),
             "titles": len(f.get("titles") or [])} for f in families]


TIERS = ("core", "near", "wide")


def broaden(cfg: dict, run, min_kept: int = 15, tiers: tuple[str, ...] = TIERS, families: list[dict] | None = None):
    """Run the search tier by tier until it keeps at least min_kept roles (or tiers run out).

    run(cfg) -> (rows, report). Returns (rows, info) where info = {'tiers_run', 'thin', 'yields', 'reports'}.
    Pass tiers=('core',) when the person wants to approve each widening step first.
    """
    families = families if families is not None else (cfg.get("families") or [])
    for f in families:
        f.setdefault("tier", "core")
    rows: list[dict] = []
    seen: set = set()
    reports: dict[str, dict] = {}
    tiers_run: list[str] = []
    for tier in tiers:
        fams = [f for f in families if f.get("tier") == tier]
        if not fams:
            continue
        got, report = run(dict(cfg, families=fams))
        tiers_run.append(tier)
        reports[tier] = report
        for r in got:
            key = (r.get("url") or "", _norm(r.get("company", "")), _norm(r.get("title", "")))
            if key in seen:
                continue
            seen.add(key)
            r["family"] = family_of(r.get("title", ""), fams) or r.get("family")
            r["family_tier"] = tier
            rows.append(r)
        if len(rows) >= min_kept:
            break
    return rows, {"tiers_run": tiers_run, "thin": len(rows) < min_kept, "kept": len(rows),
                  "yields": yields(rows, families), "reports": reports}


def load_pack(pack_id: str, root: Path | None = None) -> dict:
    """A profession pack. Uses profile.load_pack (follows `includes:`) unless a test passes its own root."""
    if root is None:
        from ..profile import load_pack as _load
        return _load(pack_id)
    from .. import yamlite
    p = root / f"{pack_id}.yaml"
    return (yamlite.load_file(p, {}) or {}) if p.exists() else {}


def yield_table(info: dict) -> str:
    """Markdown: what each title family brought in, so the person can keep or drop it."""
    lines = ["| Family | Tier | From | Roles kept |", "|---|---|---|---|"]
    for y in info.get("yields") or []:
        lines.append(f"| {y['family']} | {y['tier']} | {'your words' if y['from'] == 'you' else 'field pack'} | {y['kept']} |")
    if info.get("thin"):
        lines.append(f"\nThin market: {info.get('kept', 0)} roles after tiers {', '.join(info.get('tiers_run') or [])}.")
    return "\n".join(lines)
