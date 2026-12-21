#!/usr/bin/env python3
"""Score the search on labelled postings (see README.md here).

    python3 tests/benchmark/run.py                         both splits, one line per person
    python3 tests/benchmark/run.py --split tune --misses   what went wrong, tuning rows only
    python3 tests/benchmark/run.py --engine <folder>       run an older copy of Callback on the same rows

titles found   of the postings the person would want by title, the share the title filter keeps (any place)
recall         of the good postings (right work, right place), the share that survives filter and scoring;
               postings that state pay under the person's own floor are left out, since they asked for that
precision      of the postings scored high enough to be picked, the share that are good
too far        picks outside the distance the person gave
wrong country  picks of remote roles that are not open to the person's country
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]


def load(split: str | None = None) -> list[dict]:
    rows = [json.loads(line) for line in (HERE / "postings.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    return [r for r in rows if not split or r["split"] == split]


def judge(rows: list[dict]) -> list[dict]:
    """Run each labelled posting through the title filter, the scorer and the pick threshold."""
    from callback import cli, sources
    from callback.profile import load as load_profile
    from callback.score import parse_pay, score_all
    from callback.sources.base import make_row
    out = []
    for person in sorted({r["persona"] for r in rows}):
        prof = load_profile(ROOT / "examples" / f"demo-persona-{person}")
        cfg = cli.search_config(prof)
        cfg["families"] = [f for f in cfg.get("families") or [] if f.get("tier", "core") == "core"]
        pol = prof.scoring_policy()
        need = float((pol.get("selection") or {}).get("min_score") or 6)
        for r in (x for x in rows if x["persona"] == person):
            extra = {"allowed_locations": r["allowed_locations"]} if r.get("allowed_locations") else {}
            row = make_row(r["source"], company=r["company"], title=r["title"], url=f"https://example.com/{r['id']}",
                           location=r["location"], remote=r["remote"] or None, description=r["notes"], pay=r["pay"] or None,
                           posted_at=date.today().isoformat(), **extra)
            if r["source"] != "indeed":  # the remote boards name one country, or leave it open
                from callback.sources.boards import one_country
                row["country"] = one_country(row["location"])
            hit = sources.title_ok(row["title"], cfg)
            if hit and hasattr(sources, "screen"):
                sources.screen([row], cfg)
            kept, dropped = score_all([row], pol) if hit else ([], [])
            s = kept[0] if kept else (dropped[0] if dropped else {})
            unsure = bool(s.get("unclear"))
            yearly, _, _ = parse_pay(r["pay"])
            pay = (prof.answers.get("pay") or {}).get("by_region")[0]
            floor = float(pay["floor"]) * (2080 if pay.get("unit") == "hourly" else 1)
            out.append({**r, "low_pay": bool(yearly and yearly < floor), "titled": hit, "kept": bool(kept), "picked": bool(kept) and s["fit_score"] >= need and not unsure,
                        "score": s.get("fit_score"), "why": s.get("fit_reasons") or ["title filter"]})
    return out


def measure(judged: list[dict]) -> dict:
    wanted = [r for r in judged if r["want"]]
    rows = [r for r in judged if r["open"] != "edge" and not r["low_pay"]]
    good = [r for r in rows if r["want"] and r["open"] == "yes"]
    picks = [r for r in rows if r["picked"]]

    def share(a, b):
        return round(len(a) / len(b), 3) if b else None
    return {"postings": len(judged), "titles_found": share([r for r in wanted if r["titled"]], wanted), "good": len(good),
            "recall": share([r for r in good if r["kept"]], good), "picks": len(picks),
            "precision": share([r for r in picks if r["want"] and r["open"] == "yes"], picks),
            "too_far": len([r for r in picks if r["open"] == "no" and r["source"] == "indeed"]),
            "wrong_country": len([r for r in picks if r["open"] == "no" and r["source"] != "indeed"])}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--split", choices=["tune", "held"])
    ap.add_argument("--misses", action="store_true", help="list good postings lost and bad postings picked")
    ap.add_argument("--engine", help="folder of another copy of Callback")
    a = ap.parse_args(argv)
    sys.path.insert(0, a.engine or str(ROOT))
    print("| Rows | Person | Postings | Titles found | Good | Recall | Picks | Precision | Too far | Wrong country |\n|---|---|---|---|---|---|---|---|---|---|")
    for split in [a.split] if a.split else ["tune", "held"]:
        judged = judge(load(split))
        for person in sorted({r["persona"] for r in judged}) + ["all"]:
            m = measure([r for r in judged if person in (r["persona"], "all")])
            print(f"| {split} | {person} | " + " | ".join("-" if v is None else str(v) for v in m.values()) + " |")
        if a.misses:
            for r in judged:
                if r["open"] == "edge" or r["low_pay"]:
                    continue
                good = r["want"] and r["open"] == "yes"
                if (good and not r["kept"]) or (r["want"] and not r["titled"]) or (r["picked"] and not good):
                    print(("LOST  " if r["want"] and not r["kept"] else "WRONG "), r["id"], r["want"], r["open"], "|", r["title"], "|",
                          r["location"][:50], "|", r["score"], "|", "; ".join(r["why"][:4]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
