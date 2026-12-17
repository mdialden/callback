"""Pick which scored roles to work on now (playbook 03).

Rules: at least min_score; never a role already in the tracker; at most max_per_employer_30d
applications to one employer in 30 days (counting the tracker); tier A at tier_a_min_score and up;
stop at the daily cap or the weekly target.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from .dedupe import key as dkey
from .dedupe import norm_company


def select(scored: list[dict], policy: dict, tracker_rows: list[dict], now: datetime | None = None) -> list[dict]:
    sel = policy.get("selection") or {}
    min_score = float(sel.get("min_score") or policy.get("min_score") or 6)
    tier_a = float(sel.get("tier_a_min_score") or 8)
    per_emp = int(sel.get("max_per_employer_30d") or policy.get("max_per_employer_30d") or 2)
    cap = int(sel.get("daily_cap") or sel.get("weekly_target") or policy.get("weekly_target") or 10)
    now = now or datetime.now(timezone.utc)
    since = (now - timedelta(days=30)).strftime("%Y-%m-%d")
    seen = {r.get("dedupe_key") or dkey(r.get("company", ""), r.get("title", "")) for r in tracker_rows}
    emp_count: dict[str, int] = {}
    for r in tracker_rows:
        if (r.get("submitted_at") or "")[:10] >= since or r.get("status") in ("packed", "ready", "submitted", "confirmed"):
            c = norm_company(r.get("company", ""))
            emp_count[c] = emp_count.get(c, 0) + 1
    out = []
    for r in sorted(scored, key=lambda x: -x.get("fit_score", 0)):
        if r.get("fit_score", 0) < min_score:
            continue
        k = r.get("dedupe_key") or dkey(r.get("company", ""), r.get("title", ""))
        if k in seen:
            continue
        c = norm_company(r.get("company", ""))
        if emp_count.get(c, 0) >= per_emp:
            continue
        emp_count[c] = emp_count.get(c, 0) + 1
        seen.add(k)
        out.append({**r, "dedupe_key": k, "tier": "A" if r["fit_score"] >= tier_a else "B"})
        if len(out) >= cap:
            break
    return out
