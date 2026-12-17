"""Run every source the person's search.yaml turns on, isolate failures, and report what happened.

    rows, report = run_all(search_cfg, http)

report[source] = {"found": n, "kept": n, "status": "ok" | "blocked" | "error" | "not installed" | "needs key", "note": str}
Nothing here logs in, applies, or gets around a bot check.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

from ..http import Blocked, CapReached
from . import ats as ats_mod
from . import boards, detect, jobspy_boards, pasted
from .base import make_row  # noqa: F401  (re-export)

GENERAL = set(jobspy_boards.SITES)


def _terms(cfg: dict, cap: int) -> list[str]:
    out: list[str] = []
    for fam in cfg.get("families") or []:
        for t in (fam or {}).get("titles") or []:
            if t and t not in out:
                out.append(t)
    return out[:cap]


def _places(cfg: dict) -> list[dict]:
    return [p for p in (cfg.get("places") or []) if p and (p.get("center") or p.get("label"))]


def title_words(cfg: dict) -> list[str]:
    words = set()
    for fam in cfg.get("families") or []:
        for t in (fam or {}).get("titles") or []:
            words.add(t.lower())
    return sorted(words)


def title_ok(title: str, cfg: dict) -> bool:
    t = (title or "").lower()
    fams = cfg.get("families") or []
    if not fams:
        return True
    for fam in fams:
        excl = [e.lower() for e in (fam or {}).get("exclude") or []]
        if any(e and e in t for e in excl):
            continue
        for want in (fam or {}).get("titles") or []:
            toks = [w for w in re.split(r"\W+", want.lower()) if len(w) > 2]
            if toks and all(w in t for w in toks):
                return True
    return False


def fresh(row: dict, days: int) -> bool:
    if not row.get("posted_at") or not days:
        return True
    try:
        d = datetime.fromisoformat(row["posted_at"][:10]).replace(tzinfo=timezone.utc)
    except ValueError:
        return True
    return d >= datetime.now(timezone.utc) - timedelta(days=days)


def run_all(cfg: dict, http, *, pasted_dir=None, max_terms: int = 6, only: list[str] | None = None,
            progress=None) -> tuple[list[dict], dict]:
    ch = cfg.get("channels") or {}
    deny = {d.lower() for d in cfg.get("deny_sources") or []}
    terms = _terms(cfg, max_terms) or [""]
    places = _places(cfg) or [{}]
    window = int(cfg.get("window_days") or 30)
    report: dict[str, dict] = {}
    rows: list[dict] = []

    def want(name: str) -> bool:
        return name.lower() not in deny and (not only or name in only)

    def add(name: str, got: list[dict], filter_titles: bool = True):
        r = report.setdefault(name, {"found": 0, "kept": 0, "status": "ok", "note": ""})
        r["found"] += len(got)
        for row in got:
            if filter_titles and not title_ok(row["title"], cfg):
                continue
            if not fresh(row, window):
                continue
            rows.append(row)
            r["kept"] += 1

    def fail(name: str, status: str, note: str):
        r = report.setdefault(name, {"found": 0, "kept": 0, "status": status, "note": ""})
        r["status"], r["note"] = status, note[:200]

    def tick(msg: str):
        if progress:
            progress(msg)

    # pasted postings always count (L0)
    if pasted_dir is not None:
        add("pasted", pasted.load_dir(pasted_dir), filter_titles=False)

    for name in ch.get("general_boards") or []:
        key = str(name).lower().replace(" ", "")
        if key not in GENERAL or not want(key):
            continue
        if not jobspy_boards.available():
            fail(key, "not installed", "pip install python-jobspy to search this board")
            continue
        for p in places:
            for t in terms:
                tick(f"{key}: {t} {p.get('center') or ''}")
                try:
                    add(key, jobspy_boards.search(key, t, p.get("center") or "", p.get("country")))
                except Exception as e:  # noqa: BLE001
                    fail(key, "error", f"{type(e).__name__}: {e}")
                    break

    for group in ("government_banks", "remote_boards"):
        for name in ch.get(group) or []:
            key = str(name).lower().replace(" ", "")
            if key not in boards.BOARDS or not want(key):
                continue
            board_places = places if key in boards.BOARD_COUNTRY else [{}]
            for p in board_places:
                if key in boards.BOARD_COUNTRY and p.get("country") and boards.BOARD_COUNTRY[key] != str(p.get("country")).upper()[:2].replace("UK", "GB"):
                    continue
                for t in terms:
                    tick(f"{key}: {t} {p.get('center') or ''}")
                    try:
                        add(key, boards.fetch_board(key, http, t, p.get("center") or ""))
                    except boards.NeedsKey as e:
                        fail(key, "needs key", str(e))
                        break
                    except Blocked as e:
                        fail(key, "blocked", str(e))
                        break
                    except CapReached as e:
                        fail(key, "error", str(e))
                        break
                    except Exception as e:  # noqa: BLE001
                        fail(key, "error", f"{type(e).__name__}: {e}")
                        break
                    if key in ("remoteok", "weworkremotely", "arbeitnow"):
                        break  # these feeds ignore the term; one pull is enough

    for site in ch.get("employer_sites") or []:
        if not isinstance(site, dict):
            continue
        fam, slug = (site.get("ats") or "").lower(), site.get("slug") or ""
        company = site.get("employer") or slug
        if (not fam or not slug) and site.get("url"):
            d = detect.detect(site["url"], http)
            fam, slug = d["ats"], d["slug"]
        name = f"{fam or 'site'}:{company}"
        if fam not in ats_mod.FAMILIES or not want(fam):
            fail(name, "error" if fam != "blocked" else "blocked",
                 f"cannot read this careers site automatically ({fam or 'unknown'}); check it by hand or paste postings")
            continue
        tick(f"{fam}: {company}")
        try:
            add(name, ats_mod.board(fam, slug, company, http))
        except Blocked as e:
            fail(name, "blocked", str(e))
        except Exception as e:  # noqa: BLE001
            fail(name, "error", f"{type(e).__name__}: {e}")
    return rows, report
