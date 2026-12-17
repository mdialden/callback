from datetime import datetime, timedelta, timezone

from callback import dedupe
from callback.score import effective_policy, parse_pay, score_all
from callback.select import select

NOW = datetime(2026, 12, 16, tzinfo=timezone.utc)


def job(title, company="Co", days=1, **kw):
    return {"title": title, "company": company, "location": kw.pop("location", "Remote, US"), "country": "US", "remote": True,
            "posted_at": (NOW - timedelta(days=days)).isoformat(), "description": kw.pop("description", "HubSpot reporting"),
            "url": f"https://x/{title}", **kw}


def test_dedupe_keeps_earliest():
    rows = [job("Ops Lead", "Acme Inc.", days=1, source="a"), job("Ops Lead", "ACME", days=3, source="b")]
    out = dedupe.dedupe(rows)
    assert len(out) == 1 and out[0]["source"] == "b"


def test_parse_pay():
    lo, cur, unit = parse_pay("$60,000 - $75,000 a year")
    assert lo == 75000 and unit == "year"  # the top of the range counts against the floor
    assert parse_pay("$25/hr")[0] == 25 * 2080


def test_score_and_select(prof):
    pol = effective_policy(prof.policy, {"families": [{"name": "mops", "titles": ["Marketing Operations"]}]},
                           prof.answers, prof.skills())
    kept, dropped = score_all([job("Marketing Operations Manager"), job("Line Cook", description="grill")], pol, NOW)
    assert kept[0]["title"] == "Marketing Operations Manager"
    assert kept[0]["fit_score"] > (kept[1]["fit_score"] if len(kept) > 1 else -1)
    picked = select(kept, {"selection": {"min_score": 1}}, [], NOW)
    assert picked and picked[0]["tier"] in ("A", "B")
    again = select(kept, {"selection": {"min_score": 1}}, [{"dedupe_key": picked[0]["dedupe_key"]}], NOW)
    assert all(p["dedupe_key"] != picked[0]["dedupe_key"] for p in again)


def test_per_employer_cap():
    scored = [{**job(f"Ops {i}", "Same"), "fit_score": 9} for i in range(4)]
    assert len(select(scored, {"selection": {"min_score": 1, "max_per_employer_30d": 2}}, [], NOW)) == 2


def test_full_time_only_and_state_limits():
    from callback.score import state_limited, wrong_type
    pol = {"home_region": "OR", "employment_types": ["full_time"]}
    assert wrong_type({"title": "Support Rep", "description": "You will work as an independent contractor."}, pol)
    assert not wrong_type({"title": "Support Specialist", "description": "Full-time, benefits."}, pol)
    assert not wrong_type({"title": "Support Rep (contract)"}, {"employment_types": ["full_time", "contract"]})
    assert state_limited({"title": "CSM, Remote (NY, IN, OH)", "location": "Remote"}, pol)
    assert not state_limited({"title": "CSM (OR, WA)", "location": ""}, pol)
    assert not state_limited({"title": "CSM", "location": "Remote, US"}, pol)


def test_blank_template_policy_scores(prof):
    from pathlib import Path
    from callback import yamlite
    tpl = yamlite.load_file(Path(__file__).resolve().parents[2] / "templates" / "policy.yaml")
    tpl["scoring"]["title_families"] = [{"name": "x", "re": None, "pts": None}]
    tpl["scoring"]["years"] = {"have": 3, "over_ask_penalty_per_year": None}
    pol = effective_policy(tpl, {"families": [{"name": "m", "titles": ["Marketing Operations"]}]}, prof.answers, prof.skills())
    kept, _ = score_all([job("Marketing Operations Manager", description="5+ years of experience in HubSpot")], pol, NOW)
    assert kept and kept[0]["fit_score"] > 0
