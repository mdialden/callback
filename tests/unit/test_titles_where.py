import pytest

from callback import titles, where
from callback.score import effective_policy, score_job


def tier(title, wanted, level=None, text="", **kw):
    m = titles.match(title, [{"name": "f", "titles": [wanted] if isinstance(wanted, str) else wanted}], level=level, text=text, **kw)
    return m.tier if m else None


@pytest.mark.parametrize("title,wanted,expect", [
    ("Sr. Marketing Operations Specialist", "Marketing Operations Specialist", "exact"),
    ("Sr. Marketing Operations Technologist", "Marketing Operations Specialist", "close"),
    ("Mktg Ops Mgr", "Marketing Operations Manager", "exact"),
    ("Maint. Tech - 2nd Shift", "Maintenance Technician", "exact"),
    ("MLA - Phlebotomy", "Medical Laboratory Assistant", "exact"),
    ("RN - ICU", "Registered Nurse", "exact"),
    ("Personal Support Worker (PSW)", "Care Aide", "close"),
    ("AIN - Casual", "Assistant in Nursing", "exact"),
    ("Labourer", "Laborer", "exact"),
    ("Marketing Intern", "Marketing Operations Specialist", None),
    ("Director of Marketing Operations", "Marketing Operations Specialist", None),
    ("Marketing Manager", "Marketing Operations Specialist", None),
    ("Registered Nurse", "Care Aide", None),
])
def test_title_tiers(title, wanted, expect):
    assert tier(title, wanted) == expect


def test_wide_titles_need_their_field():
    fam = ["Warehouse Team Leader", "Shift Supervisor"]
    assert tier("Shift Supervisor", fam, text="Run the warehouse floor and despatch") == "exact"
    assert tier("Shift Supervisor", fam) == "stretch"
    assert tier("Starbucks Shift Supervisor", fam) is None


def test_refusal_says_why():
    m, why = titles.check("Director of Marketing Operations", [{"name": "f", "titles": ["Marketing Operations Specialist"]}])
    assert m is None and why == "a level above"
    m, why = titles.check("Night Nurse", [{"name": "f", "titles": ["Nurse"], "exclude": ["night"]}])
    assert m is None and "night" in why


def test_places_by_distance():
    denver = where.find("Denver, CO", "US")
    assert where.km(denver, where.find("Aurora, CO, USA", "US")) < 25
    assert where.km(denver, where.find("Aurora, IL", "US")) > 1000
    assert where.find("Nowhereville Heights, CO", "US") is None
    assert round(where.radius_km("25 miles")) == 40 and where.radius_km("30 km") == 30


@pytest.mark.parametrize("job,expect", [
    ({"location": "Remote (Argentina)"}, "closed"),
    ({"location": "Remote (LATAM, USA)"}, "open"),
    ({"location": "Remote"}, "unclear"),
    ({"location": "Remote", "allowed_locations": ["Spain", "Portugal"]}, "closed"),
    ({"location": "Remote", "allowed_locations": ["United States"]}, "open"),
    ({"location": "Worldwide"}, "open"),
    ({"location": "Remote (EMEA)"}, "closed"),
    ({"location": "Remote", "title": "Manager (DACH)"}, "closed"),
    ({"location": "Remote", "description": "You must be based in the UK or Ireland."}, "closed"),
])
def test_remote_open(job, expect):
    assert where.remote_open(job, "US", "CO")[0] == expect


def test_closed_remote_is_dropped_and_unclear_is_flagged():
    from callback.score import score_all
    pol = effective_policy({}, {"families": [{"name": "crm", "titles": ["CRM Specialist"]}]},
                           {"places": {"countries": ["US"], "regions_cities": ["Denver, CO"], "modes": ["remote", "onsite"]}}, [])
    base = {"company": "Co", "title": "CRM Specialist", "remote": True}
    s, why, _ = score_job({**base, "location": "Remote (Philippines)"}, pol)
    assert s == -1 and "not open to you" in why[0]
    kept, _ = score_all([{**base, "location": "Remote", "url": "https://example.com/1"}], pol)
    assert kept[0]["unclear"] is True


def test_benchmark_floor():
    """The matcher on labelled real postings. Rows marked `held` were never looked at while tuning."""
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "benchmark"))
    import run as bench
    for split in ("tune", "held"):
        r = bench.measure([x for x in bench.judge(bench.load()) if x["split"] == split])
        assert r["recall"] >= 0.90, (split, r)
        assert r["precision"] >= 0.80, (split, r)
        assert r["wrong_country"] == 0, (split, r)
