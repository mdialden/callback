"""Load the person's files from me/ into one object, and read record.md into structured facts.

record.md is written by the AI during onboarding, so the parser accepts both the full template
(`### Employer, City` + `- Title:` lines) and the compact chat form
(`### Employer | title | city | MM/YYYY to MM/YYYY`).
"""
from __future__ import annotations

import csv
import re
from dataclasses import dataclass, field
from pathlib import Path

from . import paths, yamlite

MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


@dataclass
class Job:
    employer: str = ""
    title: str = ""
    city: str = ""
    start: str = ""
    end: str = ""
    kind: str = ""
    duties: list[str] = field(default_factory=list)
    results: list[str] = field(default_factory=list)
    tools: list[str] = field(default_factory=list)
    licences: list[str] = field(default_factory=list)


@dataclass
class Record:
    name: str = ""
    contact: dict = field(default_factory=dict)
    titles_held: list[str] = field(default_factory=list)
    field_plain: str = ""
    summary: str = ""
    jobs: list[Job] = field(default_factory=list)
    education: list[dict] = field(default_factory=list)
    certs: list[dict] = field(default_factory=list)
    skills: list[dict] = field(default_factory=list)
    languages: list[dict] = field(default_factory=list)
    never_mention: list[str] = field(default_factory=list)
    lines: list[str] = field(default_factory=list)  # every content line, for the claims check


def mon_yyyy(s: str) -> str:
    s = (s or "").strip()
    if re.fullmatch(r"(present|current|now)", s, re.I):
        return "Present"
    m = re.fullmatch(r"(\d{1,2})/(\d{4})", s)
    if m:
        return f"{MONTHS[int(m.group(1)) - 1]} {m.group(2)}"
    m = re.fullmatch(r"(\d{4})-(\d{2})(?:-\d{2})?", s)
    if m:
        return f"{MONTHS[int(m.group(2)) - 1]} {m.group(1)}"
    return s


def _split_dates(s: str) -> tuple[str, str]:
    parts = re.split(r"\s+(?:to|-|–|—)\s+", s.strip(), maxsplit=1)
    return (parts[0].strip(), parts[1].strip()) if len(parts) == 2 else (s.strip(), "")


def _clean(item: str) -> str:
    return re.sub(r"\s*\((?:verified|unverified)\)\s*$", "", item.strip()).strip()


def _table(lines: list[str]) -> list[dict]:
    rows = [l for l in lines if l.strip().startswith("|")]
    if len(rows) < 2:
        return []
    head = [h.strip().lower() for h in rows[0].strip().strip("|").split("|")]
    out = []
    for r in rows[2:]:
        cells = [c.strip() for c in r.strip().strip("|").split("|")]
        if any(cells):
            out.append(dict(zip(head, cells)))
    return out


def parse_record(text: str) -> Record:
    rec = Record()
    m = re.search(r"^#\s*Record:\s*(.+)$", text, re.M)
    if m and "<" not in m.group(1):
        rec.name = m.group(1).strip()
    sections: dict[str, list[str]] = {}
    cur = "_"
    for line in text.splitlines():
        h = re.match(r"^##\s+(.+?)\s*$", line)
        if h and not line.startswith("###"):
            cur = h.group(1).lower()
            sections[cur] = []
        else:
            sections.setdefault(cur, []).append(line)

    def sec(*names):
        for k, v in sections.items():
            if any(k.startswith(n) for n in names):
                return v
        return []

    for line in sec("contact"):
        mm = re.match(r"^-\s*([^:]+):\s*(.+)$", line.strip())
        if mm:
            k = mm.group(1).lower()
            v = mm.group(2).strip()
            if "email" in k:
                rec.contact["email"] = v
            elif "phone" in k:
                rec.contact["phone"] = v
            elif "location" in k or "city" in k:
                rec.contact["city"] = v
            elif "name" in k and not rec.name:
                rec.name = v
            elif "link" in k or "linkedin" in k or "portfolio" in k:
                rec.contact.setdefault("links", []).append(v)
    for line in sec("headline"):
        mm = re.match(r"^-?\s*(titles[_ ]held|field in plain words)\s*:\s*(.*)$", line.strip(), re.I)
        if mm and mm.group(2).strip():
            if mm.group(1).lower().startswith("titles"):
                rec.titles_held = [t.strip() for t in re.split(r";|,(?![^()]*\))", mm.group(2)) if t.strip()]
            else:
                rec.field_plain = mm.group(2).strip()
    summ = [l.strip().strip('"') for l in sec("summary") if l.strip()]
    rec.summary = " ".join(summ)

    job: Job | None = None
    mode = ""
    for line in sec("experience", "work"):
        h3 = re.match(r"^###\s+(.+)$", line)
        if h3:
            job = Job()
            rec.jobs.append(job)
            parts = [p.strip() for p in h3.group(1).split("|")]
            if len(parts) >= 4:
                job.employer, job.title, job.city = parts[0], parts[1], parts[2]
                job.start, job.end = _split_dates(parts[3])
            else:
                emp, _, city = h3.group(1).partition(",")
                job.employer, job.city = emp.strip(), city.strip()
            mode = ""
            continue
        if job is None:
            continue
        s = line.strip()
        kv = re.match(r"^-\s*([A-Za-z ,]+?)(?:\s*\([^)]*\))?\s*:\s*(.*)$", s)
        if kv and not line.startswith("  "):
            k, v = kv.group(1).lower(), kv.group(2).strip()
            if k == "title":
                job.title = v
            elif k == "dates":
                job.start, job.end = _split_dates(v)
            elif k == "type":
                job.kind = v
            elif k.startswith("duties"):
                mode = "duties"
                if v:
                    job.duties.append(_clean(v))
            elif k.startswith("results"):
                mode = "results"
                if v:
                    job.results.append(_clean(v))
            elif k.startswith("tools"):
                job.tools = [t.strip() for t in re.split(r";|,(?![^()]*\))", v) if t.strip()]
                mode = ""
            elif k.startswith("licen"):
                job.licences = [t.strip() for t in re.split(r";|,", v) if t.strip() and t.strip().lower() != "none"]
                mode = ""
            continue
        item = re.match(r"^\s+-\s+(.+)$", line)
        if item and mode == "duties":
            job.duties.append(_clean(item.group(1)))
        elif item and mode == "results":
            job.results.append(_clean(item.group(1)))
    edu: dict | None = None
    for line in sec("education"):
        h3 = re.match(r"^###\s+(.+)$", line)
        if h3:
            parts = [p.strip() for p in h3.group(1).split("|")]
            school, _, city = parts[0].partition(",")
            edu = {"school": school.strip(), "city": city.strip()}
            if len(parts) >= 2:
                edu["credential"] = parts[1]
            rec.education.append(edu)
            continue
        kv = re.match(r"^-\s*([A-Za-z ]+):\s*(.*)$", line.strip())
        if kv and edu is not None:
            edu[kv.group(1).strip().lower()] = kv.group(2).strip()
    rec.certs = _table(sec("certifications", "certificates", "licences"))
    rec.skills = _table(sec("skills"))
    rec.languages = _table(sec("languages"))
    for line in sec("never mention"):
        mm = re.match(r"^-\s*(.+)$", line.strip())
        if mm and not mm.group(1).startswith("("):
            rec.never_mention.append(mm.group(1).strip())
    rec.lines = [l.strip(" -|") for l in text.splitlines() if l.strip() and not l.startswith("#")]
    if not rec.titles_held:
        rec.titles_held = [j.title for j in rec.jobs if j.title]
    return rec


@dataclass
class Profile:
    root: Path
    answers: dict
    policy: dict
    search: dict
    facts: dict
    record: Record
    progress: dict

    @property
    def guidance(self) -> str:
        return ((self.answers.get("preferences") or {}).get("guidance_level") or "some_help").replace(" ", "_")

    def permission(self, level: str) -> bool:
        if level == "L0":
            return True
        perms = self.answers.get("permissions") or {}
        v = perms.get(level)
        return v is True or str(v).lower() in ("yes", "true", "granted")

    @property
    def name(self) -> str:
        ident = self.answers.get("identity") or {}
        return ident.get("preferred_name") or ident.get("legal_name") or self.record.name or ""

    def contact(self) -> dict:
        ident = self.answers.get("identity") or {}
        c = dict(self.record.contact)
        for k in ("email", "phone"):
            if ident.get(k):
                c[k] = ident[k]
        addrs = ident.get("addresses") or []
        if addrs and isinstance(addrs, list) and isinstance(addrs[0], dict) and addrs[0].get("city"):
            a = addrs[0]
            c["city"] = ", ".join(x for x in [a.get("city"), a.get("region")] if x)
        links = ident.get("links") or {}
        if isinstance(links, dict):
            c["links"] = [v for v in links.values() if v] or c.get("links", [])
        return c

    @property
    def pack_ids(self) -> list[str]:
        """Profession packs the person picked (answers.field.pack or goal.field_pack; one id or a list)."""
        v = (self.answers.get("field") or {}).get("pack") or (self.answers.get("goal") or {}).get("field_pack")
        ids = v if isinstance(v, list) else [v] if v else []
        return [str(i).strip() for i in ids if str(i or "").strip()]

    def pack(self) -> dict:
        """The person's profession pack, or several merged into one (lists joined, maps combined)."""
        return merge_packs([load_pack(i) for i in self.pack_ids])

    def credentials(self) -> list[str]:
        """Every licence, ticket and certificate on file: record table, job licences, answers, facts."""
        out = [str(c.get("name") or "") for c in self.record.certs if isinstance(c, dict)]
        for j in self.record.jobs:
            out += j.licences
        for ed in self.record.education:  # a college certificate or diploma is a credential too
            if isinstance(ed, dict):
                out += [" ".join(str(ed.get(k) or "") for k in ("credential", "field")).strip()]
        for c in (self.answers.get("training") or {}).get("certifications") or []:
            out.append(str(c.get("name") or "") if isinstance(c, dict) else str(c or ""))
        for c in self.facts.get("credentials") or []:
            out.append(" ".join(str(v) for v in c.values() if v) if isinstance(c, dict) else str(c or ""))
        seen, uniq = set(), []
        for c in out:
            c = c.strip()
            if c and c.lower() not in seen:
                seen.add(c.lower())
                uniq.append(c)
        return uniq

    def scoring_policy(self) -> dict:
        """policy.yaml filled from the person's answers, record and profession pack; facts.yaml employer
        conflicts become selection conflicts."""
        from .score import effective_policy
        search = self.search or {}
        words = (self.answers.get("goal") or {}).get("target_work")
        if words and not search.get("families"):  # score with the same titles the search looked for
            from .sources.families import families_from_words
            search = {**search, "families": [f for f in families_from_words(words, self.pack()) if f.get("tier") == "core"]}
        pol = effective_policy(self.policy, search, self.answers, self.skills(), pack=self.pack(),
                               credentials=self.credentials())
        conf = [c for c in self.facts.get("employer_conflicts") or [] if c]
        if conf:
            pol["conflict_employers"] = list(pol.get("conflict_employers") or []) + [
                c for c in conf if not isinstance(c, dict) or c.get("employer") or c.get("name")]
            pats = [c.get("company_pattern") for c in conf if isinstance(c, dict) and c.get("company_pattern")]
            if pats:
                ec = dict(pol.get("employer_conflict") or {})
                ec["active"] = True
                ec["company_patterns"] = list(ec.get("company_patterns") or []) + pats
                pol["employer_conflict"] = ec
        return pol

    def skills(self) -> list[str]:
        out = [s.get("skill", "") for s in self.record.skills if s.get("skill")]
        for j in self.record.jobs:
            out += [re.sub(r"\s*\(.*?\)", "", t).strip() for t in j.tools]
        seen, uniq = set(), []
        for s in out:
            if s and s.lower() not in seen:
                seen.add(s.lower())
                uniq.append(s)
        return uniq


def load_pack(pack_id: str, kind: str = "professions", _depth: int = 0) -> dict:
    """packs/<kind>/<id>.yaml, or {} when there is no such pack."""
    pid = re.sub(r"[^a-z0-9-]", "", str(pack_id or "").lower())
    p = paths.ROOT / "packs" / kind / f"{pid}.yaml"
    if not pid or not p.is_file():
        return {}
    pack = yamlite.load_file(p)
    inc = [i for i in pack.get("includes") or [] if i and i != pid] if isinstance(pack, dict) else []
    if inc and _depth < 3:
        merged = merge_packs([pack] + [load_pack(i, kind, _depth + 1) for i in inc])
        merged.update({k: pack[k] for k in ("id", "name", "covers") if pack.get(k)})
        return merged
    return pack


def list_packs(kind: str = "professions") -> list[str]:
    d = paths.ROOT / "packs" / kind
    return sorted(p.stem for p in d.glob("*.yaml") if not p.stem.startswith("_")) if d.is_dir() else []


def merge_packs(packs: list[dict]) -> dict:
    packs = [p for p in packs if p]
    if len(packs) <= 1:
        return packs[0] if packs else {}
    out: dict = {"id": "+".join(str(p.get("id")) for p in packs), "name": " and ".join(str(p.get("name")) for p in packs)}
    for p in packs:
        for k, v in p.items():
            if k in ("id", "name"):
                continue
            if isinstance(v, list):
                out.setdefault(k, [])
                out[k] += [x for x in v if x not in out[k]]
            elif isinstance(v, dict):
                cur = out.setdefault(k, {})
                for kk, vv in v.items():
                    if isinstance(vv, list):
                        cur[kk] = list(cur.get(kk) or []) + [x for x in vv if x not in (cur.get(kk) or [])]
                    else:
                        cur.setdefault(kk, vv)
            else:
                out.setdefault(k, v)
    return out


def parse_progress(text: str) -> dict:
    out = {}
    for line in text.splitlines():
        m = re.match(r"^([a-z_]+):\s*(.*)$", line.strip())
        if m:
            out[m.group(1)] = m.group(2).strip()
    return out


def load(root: Path | None = None) -> Profile:
    root = root or paths.me_dir()
    rec_text = (root / "record.md").read_text(encoding="utf-8") if (root / "record.md").is_file() else ""
    prog = (root / "progress.md").read_text(encoding="utf-8") if (root / "progress.md").is_file() else ""
    return Profile(root=root, answers=yamlite.load_file(root / "answers.yaml"), policy=yamlite.load_file(root / "policy.yaml"),
                   search=yamlite.load_file(root / "search.yaml"), facts=yamlite.load_file(root / "facts.yaml"),
                   record=parse_record(rec_text), progress=parse_progress(prog))


def read_csv(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    with path.open(newline="", encoding="utf-8") as f:
        return [dict(r) for r in csv.DictReader(f)]
