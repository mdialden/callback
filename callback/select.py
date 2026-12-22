"""Pick which scored roles to work on now (playbook 03).

select(scored, policy, tracker_rows, now) -> picked rows (each with dedupe_key and tier A/B)
select_jobs(scored, policy, tracker_rows, prior_picks, now, limit) -> (picked, rejected with reject_reason)

Rules, in order (each came from a real mistake in the private engine):
- at least min_score;
- never the same role twice: same company+title key, same URL, or the same role under a slightly
  different spelling ("Acme" vs "Acme Inc.", "Sr." vs "Senior"), against the tracker and this run;
  a role picked in the last reselect_days is not picked again;
- blocklist and employer conflicts (policy.employer_conflict and policy.conflict_employers, which can
  come from facts.yaml employer_conflicts);
- at most max_per_employer_30d applications to one employer in 30 days (default 2), counting the
  tracker and this run;
- daily_cap (minus roles already picked today) and the weekly target (minus roles picked in the last
  7 days), and an optional limit;
- no job board takes more than max_source_share of the picks (default 0.4) while another source has a role
  nearly as good, and remote roles take no more than that share for someone who also wants local work;
  an employer's own board counts by employer, so it is never held back;
- a role that may not be open to the person (`unclear`) is listed for checking, never picked;
- tier A for roles at tier_a_min_score and up, at most tier_a_per_week in a rolling 7 days and
  tier_a_per_day per day; everything else is tier B.
"""
from __future__ import annotations

import math
import re
from datetime import datetime, timedelta, timezone

from .dedupe import canonical_url, fuzzy_same, norm_company, role_key
from .dedupe import key as dkey

APPLIED = {"packed", "ready", "filled", "submitted", "confirmed", "replied", "interview", "offer", "needs_you"}
GONE = {"skipped", "expired", "closed", "withdrawn"}
DATE_FIELDS = ("submitted_at", "selected_at", "found_at", "created_at", "updated_at")


def _dt(s) -> datetime | None:
    if not s:
        return None
    s = str(s).strip()
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00").replace(" ", "T"))
    except ValueError:
        try:
            dt = datetime.strptime(s[:10], "%Y-%m-%d")
        except ValueError:
            return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _when(r: dict) -> datetime | None:
    for f in DATE_FIELDS:
        d = _dt(r.get(f))
        if d:
            return d
    return None


def _int(v, default: int) -> int:
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return default


def _float(v, default: float) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def _is_remote(r: dict) -> bool:
    lane = str(r.get("lane") or "")
    return "remote" in lane.lower() if lane else bool(r.get("remote"))


def employer_conflict(job: dict, policy: dict) -> str | None:
    ec = policy.get("employer_conflict") or {}
    company = str(job.get("company") or "")
    desc = str(job.get("description") or "")[:6000]
    if ec.get("active"):
        lanes = set(ec.get("lanes") or [])
        if not lanes or job.get("lane") in lanes:
            reason = ec.get("rule") or ec.get("reason") or "conflict with your current employer"
            for p in ec.get("company_patterns") or []:
                if p and re.search(p, company, re.I):
                    return f"employer conflict: {reason}"
            for p in ec.get("description_patterns") or []:
                if p and re.search(p, desc, re.I):
                    return f"employer conflict: {reason}"
    for e in policy.get("conflict_employers") or []:
        name = e.get("employer") if isinstance(e, dict) else e
        nk = norm_company(str(name or ""))
        ck = norm_company(company)
        if nk and ck and (nk == ck or (len(nk) > 3 and re.search(rf"\b{re.escape(nk)}\b", ck))):
            return f"employer conflict: {name}"
    return None


def select_jobs(scored: list[dict], policy: dict, tracker_rows: list[dict], prior_picks: list[dict] | None = None,
                now: datetime | None = None, limit: int | None = None) -> tuple[list[dict], list[dict]]:
    sel = policy.get("selection") or {}
    now = now or datetime.now(timezone.utc)
    today = now.date().isoformat()
    min_score = _float(sel.get("min_score") if sel.get("min_score") not in (None, "") else policy.get("min_score"), 6)
    a_min = _float(sel.get("tier_a_min_score"), 8)
    per_emp = _int(sel.get("max_per_employer_30d") or policy.get("max_per_employer_30d"), 2)
    weekly = _int(sel.get("weekly_target") or policy.get("weekly_target"), 0)
    daily = _int(sel.get("daily_cap"), 0)
    reselect = timedelta(days=_int(sel.get("reselect_days"), 14))
    # picks set aside when the search moved: they do not use up the limits, and the same role may be picked in the new area
    aside = {role_key(r.get("dedupe_key") or dkey(r.get("company", ""), r.get("title", ""))) for r in tracker_rows if r.get("status") == "outside_area"}
    tracker_rows = [r for r in tracker_rows if r.get("status") != "outside_area"]
    prior = [p for p in prior_picks or [] if role_key(p.get("dedupe_key") or dkey(p.get("company", ""), p.get("title", ""))) not in aside]
    # tracker rows with a selected_at count as earlier picks too
    prior += [r for r in tracker_rows if r.get("selected_at")]

    live = [r for r in tracker_rows if str(r.get("status") or "") not in GONE]
    seen_keys = {role_key(r.get("dedupe_key") or dkey(r.get("company", ""), r.get("title", ""))) for r in live}
    seen_urls = {canonical_url(r.get("url") or r.get("apply_route") or "") for r in tracker_rows} - {""}
    done = [(r.get("company", ""), r.get("title", "")) for r in live]
    for p in prior:
        at = _dt(p.get("selected_at"))
        if at and now - at <= reselect:
            seen_keys.add(role_key(p.get("dedupe_key") or dkey(p.get("company", ""), p.get("title", ""))))

    emp_count: dict[str, int] = {}
    since = now - timedelta(days=30)
    for r in tracker_rows:
        st = str(r.get("status") or "")
        if st not in APPLIED and not r.get("submitted_at"):
            continue
        when = _when(r)
        if when is None or when >= since:
            c = norm_company(r.get("company", ""))
            emp_count[c] = emp_count.get(c, 0) + 1

    week_ago = now - timedelta(days=7)
    picked_today = sum(1 for p in prior if str(p.get("selected_at", ""))[:10] == today)
    picked_week = sum(1 for p in prior if (_dt(p.get("selected_at")) or now - timedelta(days=99)) >= week_ago)
    caps = []
    if daily:
        caps.append(daily - picked_today)
    if weekly:
        caps.append(weekly - picked_week)
    if limit is not None:
        caps.append(limit)
    cap = min(caps) if caps else 10
    a_week = sum(1 for p in prior if p.get("tier") == "A" and (_dt(p.get("selected_at")) or now - timedelta(days=99)) >= week_ago)
    a_day = sum(1 for p in prior if p.get("tier") == "A" and str(p.get("selected_at", ""))[:10] == today)
    a_left = min(_int(sel.get("tier_a_per_week"), 10 ** 6) - a_week, _int(sel.get("tier_a_per_day"), 10 ** 6) - a_day)

    from .score import blocked
    out, rejected = [], []
    share = max(2, math.ceil(cap * _float(sel.get("max_source_share"), 0.4))) if cap > 0 else 0
    local_too = any(isinstance(l, dict) and not l.get("remote") for l in (policy.get("scoring") or {}).get("lanes") or [])
    by_source: dict[str, int] = {}
    waiting: list[dict] = []

    def crowds(r) -> bool:
        if not r.get("own_board") and by_source.get(str(r.get("source")), 0) >= share:
            return True
        return local_too and _is_remote(r) and by_source.get("(remote)", 0) >= share

    def queue():
        """Best first. A role held back for balance returns when the next one is over 1.5 points weaker, or at the end."""
        for r in sorted(scored, key=lambda x: (-_float(x.get("fit_score"), 0), local_too and _is_remote(x), str(x.get("company", "")))):
            while waiting and _float(waiting[0].get("fit_score"), 0) - _float(r.get("fit_score"), 0) > 1.5:
                yield waiting.pop(0), True
            yield r, False
        while waiting:
            yield waiting.pop(0), True

    for r, returned in queue():
        k = r.get("dedupe_key") or dkey(r.get("company", ""), r.get("title", ""))
        url = canonical_url(r.get("url") or "")
        fs = _float(r.get("fit_score"), 0)
        reason = None
        if r.get("unclear") and fs >= min_score:
            reason = next((str(x) for x in r.get("fit_reasons") or [] if "not clear" in str(x) or "not known" in str(x)), "check where it is open")
        elif fs < min_score:
            reason = f"score {fs:g} under your minimum {min_score:g}"
        elif role_key(k) in seen_keys or (url and url in seen_urls) or any(
                fuzzy_same(r.get("company", ""), r.get("title", ""), c, t) for c, t in done):
            reason = "same role already tracked or picked"
        else:
            reason = blocked(r, policy) or employer_conflict(r, policy)
        c = norm_company(r.get("company", ""))
        if not reason and emp_count.get(c, 0) >= per_emp:
            reason = f"{emp_count.get(c)} applications to this employer in 30 days (max {per_emp})"
        if not reason and len(out) >= cap:
            reason = "daily or weekly cap reached"
        if not reason and not returned and crowds(r):
            waiting.append(r)
            continue
        if reason:
            rejected.append({**r, "dedupe_key": k, "reject_reason": reason})
            continue
        emp_count[c] = emp_count.get(c, 0) + 1
        by_source[str(r.get("source"))] = by_source.get(str(r.get("source")), 0) + 1
        if _is_remote(r):
            by_source["(remote)"] = by_source.get("(remote)", 0) + 1
        seen_keys.add(role_key(k))
        if url:
            seen_urls.add(url)
        done.append((r.get("company", ""), r.get("title", "")))
        tier = "A" if fs >= a_min and a_left > 0 else "B"
        if tier == "A":
            a_left -= 1
        out.append({**r, "dedupe_key": k, "tier": tier, "selected_at": now.isoformat()})
    out.sort(key=lambda r: -_float(r.get("fit_score"), 0))
    return out, rejected


def select(scored: list[dict], policy: dict, tracker_rows: list[dict], now: datetime | None = None,
           prior_picks: list[dict] | None = None, limit: int | None = None) -> list[dict]:
    return select_jobs(scored, policy, tracker_rows, prior_picks, now, limit)[0]
