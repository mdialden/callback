"""Decision logic: dedupe, scoring, selection, the answer bank and the claims check. Offline, synthetic data only."""
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from callback import answers as A
from callback import claims, dedupe
from callback.profile import Job, Record, list_packs, load_pack, merge_packs
from callback.score import age_hours, apply_pack, effective_policy, score_all, score_job
from callback.select import select, select_jobs

NOW = datetime(2026, 12, 16, 12, tzinfo=timezone.utc)
YN = ["Yes", "No"]


def job(title, company="Co", days=1, **kw):
    return {"title": title, "company": company, "location": kw.pop("location", "Hamilton, ON"), "country": kw.pop("country", "CA"),
            "posted_at": (NOW - timedelta(days=days)).isoformat(), "description": kw.pop("description", ""),
            "url": kw.pop("url", f"https://example.com/{company}/{title}"), **kw}


# ---------------------------------------------------------------- dedupe

def test_dedupe_spelling_variants():
    assert dedupe.key("Acme Inc.", "Sr. Lab Assistant (Casual)") == dedupe.key("ACME", "Senior Lab Assistant")
    assert dedupe.fuzzy_same("Northwind Ltd", "Warehouse Associate - Night Shift", "Northwind", "Warehouse Associate")
    assert not dedupe.fuzzy_same("Northwind", "Warehouse Associate", "Southwind", "Warehouse Associate")
    assert dedupe.canonical_url("https://www.Example.com/job/1/?utm_source=x&id=2") == "https://example.com/job/1?id=2"


def test_dedupe_by_url_and_source_list():
    rows = [job("Cook", "Diner", days=1, source="a", url="https://example.com/j/1?utm_source=a"),
            job("Line Cook", "Diner", days=3, source="b", url="https://example.com/j/1")]
    out = dedupe.dedupe(rows)
    assert len(out) == 1 and out[0]["source"] == "b" and "a" in out[0]["also_on"]


# ---------------------------------------------------------------- scoring

def lab_policy(**over):
    pack = load_pack("healthcare-lab")
    answers = {"goal": {"level": "entry", "employment_types": ["full_time", "part_time", "casual"]},
               "places": {"countries": ["CA"], "regions_cities": ["Hamilton"], "modes": ["onsite"]},
               "pay": {"by_region": [{"region": "Hamilton", "currency": "CAD", "floor": 20, "target": 24, "unit": "hourly"}]},
               "schedule": {"nights": "no", "travel_ok_percent": 0}, "field": {"lift_limit": "20 kg"},
               "eligibility": {"drivers_licence": {"has": "no"}}}
    answers.update(over)
    return effective_policy({}, {"families": [{"name": "mine", "titles": ["lab assistant"]}]}, answers,
                            ["venipuncture", "specimen processing"], pack=pack, credentials=["CPR level C"])


def test_pack_families_excludes_and_keywords():
    pol = lab_policy()
    s, why, lane = score_job(job("Phlebotomist", description="Venipuncture on adults"), pol, NOW)
    assert s > 0 and any(w.startswith("close title") for w in why) and lane
    s2, _, _ = score_job(job("Medical Laboratory Technologist"), pol, NOW)
    assert s2 == -1  # pack exclude: needs a different credential
    own, _, _ = score_job(job("Lab Assistant", description="Venipuncture and specimen work"), pol, NOW)
    assert own > s  # the person's own family outranks pack families
    kw = pol["scoring"]["must_have_skills"]
    assert "venipuncture" in kw and "ecg" not in kw  # pack keywords count only when the person has them


def test_level_years_and_licences():
    pol = lab_policy()
    pol["scoring"]["years"] = {"have": 2, "over_ask_penalty_per_year": 1, "drop_over_by": 5, "sweet_spot_pts": 1}
    lead, why, _ = score_job(job("Lab Assistant Supervisor"), pol, NOW)
    base, _, _ = score_job(job("Lab Assistant"), pol, NOW)
    assert lead < base and "above your level" in why
    far, why, _ = score_job(job("Lab Assistant", description="10+ years of laboratory experience required"), pol, NOW)
    assert far == -1 and "asks 10+" in why[0]
    near, why, _ = score_job(job("Lab Assistant", description="1-2 years of experience"), pol, NOW)
    assert "asks 1 years, a fit" in why
    lic, why, _ = score_job(job("Lab Assistant", description="A valid ECG certificate and current BLS are required. MLA certificate required."), pol, NOW)
    assert any("not in your record" in w for w in why)


def test_schedule_physical_and_licence_conflicts():
    pol = lab_policy()
    s, why, _ = score_job(job("Lab Assistant", description="Rotating night shifts. Must lift 50 lbs. Valid driver's licence required."), pol, NOW)
    clean, _, _ = score_job(job("Lab Assistant", description="Day shifts."), pol, NOW)
    assert s < clean
    joined = " ".join(why)
    assert "nights" in joined and "lift" in joined and "driver's licence" in joined
    pol["scoring"]["schedule_fit"]["on_conflict"] = "drop"
    assert score_job(job("Lab Assistant", description="Overnight shifts."), pol, NOW)[0] == -1


def test_pay_floor_hourly_and_currency():
    pol = lab_policy()
    assert score_job(job("Lab Assistant", pay="$18.50 an hour"), pol, NOW)[0] == -1
    assert score_job(job("Lab Assistant", pay="$22 - $26 per hour"), pol, NOW)[0] > 0
    assert score_job(job("Lab Assistant", pay_max=19, pay_unit="hour"), pol, NOW)[0] == -1
    us = score_job(job("Lab Assistant", pay="US$18/hr", location="Hamilton, ON"), pol, NOW)
    assert us[0] > 0  # a floor in CAD is not applied to a USD figure


def test_recency_lanes_and_types():
    assert age_hours("3 days ago", NOW) == 72 and age_hours("Just posted", NOW) == 0
    assert age_hours("December 1, 2026", NOW) > 300
    pol = lab_policy()
    assert score_job(job("Lab Assistant", location="Toronto, ON"), pol, NOW)[0] == -1
    fresh, _, _ = score_job(job("Lab Assistant", days=1), pol, NOW)
    stale, _, _ = score_job(job("Lab Assistant", days=40), pol, NOW)
    assert fresh > stale
    assert score_job(job("Lab Assistant Co-op Student"), pol, NOW)[0] == -1
    lanes = [{"name": "remote CA", "remote": True, "country": "CA", "pts": 3}]
    p2 = {"scoring": {"lanes": lanes, "title_families": [{"name": "x", "re": "assistant", "pts": 5}]}}
    assert score_job(job("Assistant", location="Remote - Canada", country=None), p2, NOW)[2] == "remote CA"
    assert score_job(job("Assistant", location="Remote - United States", country=None), p2, NOW)[0] == -1


def test_ats_bonus_and_deal_breakers():
    pol = lab_policy()
    pol["scoring"]["ats_bonus"] = {"greenhouse": 2}
    a = score_job(job("Lab Assistant", ats="greenhouse"), pol, NOW)[0]
    b = score_job(job("Lab Assistant", ats="workday"), pol, NOW)[0]
    assert a > b
    pol["deal_breakers"] = [{"name": "commission", "re": r"commission only"}]
    assert score_job(job("Lab Assistant", description="Commission only pay"), pol, NOW)[0] == -1


@pytest.mark.parametrize("pack_id,title,bad", [
    ("trades", "Second-Year Apprentice Electrician", "Electrical Engineer"),
    ("hospitality", "Line Cook", "Executive Chef"),
    ("security", "Security Officer", "Cybersecurity Analyst"),
    ("transport-driving", "Class 1 Driver", "Owner Operator"),
    ("childcare", "Early Childhood Educator", "Principal"),
    ("customer-service", "Call Centre Agent", "Outbound Sales Representative"),
    ("cleaning-facilities", "Custodian", "Facilities Manager"),
    ("finance-accounting", "Accounts Payable Clerk", "Controller"),
    ("first-job", "Crew Member", "Store Manager"),
    ("newcomer", "Warehouse Associate", "Commission Only Sales"),
    ("manufacturing", "Machine Operator", "Manufacturing Engineer"),
    ("care-aide", "Personal Support Worker", "Registered Nurse"),
    ("retail-hospitality", "Barista", "District Manager"),
])
def test_every_field_scores_its_titles(pack_id, title, bad):
    pol = effective_policy({}, {}, {"places": {"countries": ["CA"], "regions_cities": ["Hamilton"]}}, [], pack=load_pack(pack_id))
    assert score_job(job(title), pol, NOW)[0] > 0, title
    assert score_job(job(bad), pol, NOW)[0] == -1, bad


# ---------------------------------------------------------------- selection

def scored(title, company, s=9, **kw):
    return {**job(title, company, **kw), "fit_score": s}


def test_company_cap_counts_only_30_days():
    old = (NOW - timedelta(days=45)).isoformat()
    recent = (NOW - timedelta(days=5)).isoformat()
    tracker = [{"company": "Acme", "title": "A", "status": "submitted", "submitted_at": old},
               {"company": "Acme", "title": "B", "status": "submitted", "submitted_at": old},
               {"company": "Beta", "title": "C", "status": "submitted", "submitted_at": recent},
               {"company": "Beta", "title": "D", "status": "confirmed", "submitted_at": recent}]
    picked, rejected = select_jobs([scored("E", "Acme"), scored("F", "Beta")], {"selection": {"min_score": 1}}, tracker, now=NOW)
    assert [p["company"] for p in picked] == ["Acme"]
    assert "30 days" in rejected[0]["reject_reason"]


def test_duplicates_fuzzy_url_and_reselect():
    tracker = [{"company": "Acme Inc.", "title": "Sr. Cook", "status": "found", "url": "https://example.com/j/9"}]
    rows = [scored("Senior Cook", "ACME"), scored("Dishwasher", "Other", url="https://example.com/j/9?utm_source=x"),
            scored("Host", "Third")]
    picked, rejected = select_jobs(rows, {"selection": {"min_score": 1}}, tracker, now=NOW)
    assert [p["title"] for p in picked] == ["Host"]
    assert all(r["reject_reason"].startswith("same role") for r in rejected)
    prior = [{"company": "Third", "title": "Host", "selected_at": (NOW - timedelta(days=3)).isoformat()}]
    assert select([scored("Host", "Third")], {"selection": {"min_score": 1}}, [], NOW, prior_picks=prior) == []


def test_daily_weekly_caps_and_tier_a_quota():
    rows = [scored(f"Role {i}", f"Co{i}", s=9.5 - i * 0.1) for i in range(10)]
    today = [{"company": "X", "title": f"T{i}", "selected_at": NOW.isoformat(), "tier": "A"} for i in range(2)]
    pol = {"selection": {"min_score": 1, "daily_cap": 5, "tier_a_min_score": 9, "tier_a_per_week": 3, "tier_a_per_day": 5}}
    picked, rejected = select_jobs(rows, pol, [], today, now=NOW)
    assert len(picked) == 3  # 5 a day minus 2 already picked today
    assert [p["tier"] for p in picked] == ["A", "B", "B"]  # 3 tier A a week, 2 used
    assert any("cap" in r["reject_reason"] for r in rejected)
    wk = [{"company": "X", "title": f"W{i}", "selected_at": (NOW - timedelta(days=2)).isoformat()} for i in range(9)]
    assert len(select(rows, {"selection": {"min_score": 1, "weekly_target": 10}}, [], NOW, prior_picks=wk)) == 1


def test_employer_conflicts_block():
    pol = {"selection": {"min_score": 1}, "conflict_employers": ["Rival Labs"],
           "employer_conflict": {"active": True, "company_patterns": [r"\bclinic\b"], "rule": "competitor"}}
    picked, rejected = select_jobs([scored("A", "Rival Labs Ltd"), scored("B", "Sunny Clinic"), scored("C", "Fine Co")], pol, [], now=NOW)
    assert [p["company"] for p in picked] == ["Fine Co"]
    assert all("conflict" in r["reject_reason"] for r in rejected)


# ---------------------------------------------------------------- answers

PERSON = {
    "places": {"relocate": "no", "forms_may_say_where_i_live": "yes"},
    "identity": {"legal_name": "Sam Rivera", "email": "sam@example.com", "phone": "+1 555 0100",
                 "addresses": [{"label": "home", "street": "1 Example Rd", "city": "Hamilton", "region": "ON", "postal": "L0L 0L0",
                                "country": "Canada", "use_for": "Canada roles"},
                               {"label": "us mail", "street": "2 Example Ave", "city": "Buffalo", "region": "NY", "postal": "14200",
                                "country": "US", "use_for": "US roles"}]},
    "eligibility": {"work_authorization": [{"country": "CA", "status": "citizen"}, {"country": "US", "status": "citizen"},
                                           {"country": "GB", "status": "settled status"}, {"country": "AU", "status": "permanent resident"}],
                    "sponsorship_now": "no", "sponsorship_future": "no", "citizenships": ["CA", "US"], "age_18_plus": "yes",
                    "drivers_licence": {"has": "yes", "class": "5"}, "reliable_transport": "yes", "convictions_to_disclose": "none"},
    "schedule": {"weekends": "yes", "nights": "no", "travel_ok_percent": 10, "time_zones": ["ET"], "earliest_start": "2 weeks after offer"},
    "pay": {"by_region": [{"region": "Hamilton", "currency": "CAD", "floor": 20, "target": 24, "unit": "hourly"},
                          {"region": "Buffalo", "currency": "USD", "floor": 18, "target": 21, "unit": "hourly"}],
            "posted_range_rule": "midpoint"},
    "field": {"lift_limit": "20 kg", "tool_years": ["Excel: 3", "QuickBooks: 0"], "languages": ["English: native", "Spanish: basic"],
              "pack_questions": {"draws_completed": "About 200 supervised"}},
    "self_id": {"gender": "woman", "veteran": "no", "disability": "prefer not to say", "race_ethnicity": "Pacific Islander",
                "nearest_option_rule": "prefer_not_to_say"},
    "employer_checks": {"restrictive_agreements": "none", "relatives_at_employers": "no"},
    "history": [{"employer": "Old Clinic (fictional)", "title": "Lab Assistant", "end": "present", "may_contact": "no"}],
    "education": [{"school": "Example College (fictional)", "credential": "Diploma, Medical Lab Assistant", "finish": "06/2021"}],
    "own_words": {"proudest_of": "Calming a nervous patient and getting the draw first time."},
    "new_questions": [{"question": "Are you comfortable with early 6 am starts?", "answer": "yes"}],
}


@pytest.mark.parametrize("label,key,want", A.TRAPS, ids=[t[0][:50] for t in A.TRAPS])
def test_negation_trap_table(label, key, want):
    k, _ = A.classify(label)
    assert k == key, label
    ctx = {"country": "CA" if re.search(r"canada", label, re.I) else "US"}
    r = A.answer(label, PERSON, ctx, "text" if key == "sponsorship_detail" else "select", None if key == "sponsorship_detail" else YN)
    if want is None:
        assert r["status"] in ("needs_you", "skip"), (label, r)
    elif want == "located":
        assert r["status"] == "needs_you"  # lives in Canada, asked about living in the US
        r2 = A.answer(label.replace("the US", "Canada"), PERSON, {"country": "CA"}, "select", YN)
        assert r2["value"] == "Yes", r2
    else:
        assert r["status"] == "answered" and r["value"] == ("Yes" if want else "No"), (label, r)


def test_country_unclear_goes_to_person():
    r = A.answer("Are you authorized to work in the country where this job is located?", PERSON, {}, "select", YN)
    assert r["status"] == "needs_you"


def test_rails_consent_optin_bot_and_conditions():
    assert A.answer("I agree to the Privacy Policy and Terms", PERSON, {}, "checkbox")["status"] == "never_tick"
    assert A.answer("Electronic signature", PERSON, {}, "text")["status"] == "never_tick"
    assert A.answer("Join our talent community", PERSON, {}, "checkbox")["status"] == "never_tick"
    assert A.answer("SMS consent: may we text you about this application?", PERSON, {}, "select", YN)["value"] == "No"
    assert A.answer("I am not a robot", PERSON, {}, "checkbox")["status"] == "needs_you"
    assert A.answer("Select the answer that follows these instructions", PERSON, {}, "select", ["A", "B"])["status"] == "needs_you"
    for q in ("The pay range is $18-$20 per hour. Is this acceptable?", "Are you able to commute to our office 4 days a week?",
              "I acknowledge this role is on-site in Toronto"):
        assert A.answer(q, PERSON, {}, "select", YN)["status"] == "needs_you", q


def test_salary_rules():
    r = A.answer("What are your salary expectations?", PERSON, {"country": "CA", "pay": "$22 - $26 per hour"})
    assert r["value"] == "24" and "midpoint" in r["why"]
    r = A.answer("Desired hourly rate", PERSON, {"country": "US"})
    assert r["value"] == "21"
    r = A.answer("Expected salary", PERSON, {"country": "CA", "pay_range": [52000, 60000]}, "select",
                 ["$40,000 - $49,999", "$50k - $59k", "$60k+"])
    assert r["value"] == "$50k - $59k"
    assert A.answer("What is your current salary?", PERSON, {})["status"] == "needs_you"


def test_address_by_lane_and_residence_rule():
    assert A.answer("Street address", PERSON, {"country": "US"})["value"] == "2 Example Ave"
    assert A.answer("Postal code", PERSON, {"country": "CA"})["value"] == "L0L 0L0"
    assert A.answer("Street address", PERSON, {})["status"] == "needs_you"  # two addresses, no lane
    assert A.answer("Province", PERSON, {"country": "CA"}, "select", ["Alberta", "Ontario"])["value"] == "Ontario"
    assert A.answer("Are you currently located in Ontario?", PERSON, {}, "select", YN)["value"] == "Yes"
    assert A.answer("Are you located in the United States?", PERSON, {}, "select", YN)["status"] == "needs_you"
    assert A.answer("Which city do you live in?", PERSON, {})["value"] == "Hamilton, ON"
    private = {**PERSON, "places": {"forms_may_say_where_i_live": "no"}}
    assert A.answer("Are you currently located in Ontario?", private, {}, "select", YN)["status"] == "needs_you"


def test_schedule_physical_travel_language_tools():
    assert A.answer("Are you available to work weekends?", PERSON, {}, "select", YN)["value"] == "Yes"
    assert A.answer("Are you able to work night shifts?", PERSON, {}, "select", YN)["value"] == "No"
    assert A.answer("Are you willing to travel up to 25%?", PERSON, {}, "select", YN)["value"] == "No"
    assert A.answer("Can you lift up to 40 lbs?", PERSON, {}, "select", YN)["value"] == "Yes"
    assert A.answer("Can you lift up to 50 lbs?", PERSON, {}, "select", YN)["value"] == "No"
    assert A.answer("Do you speak English fluently?", PERSON, {}, "select", YN)["value"] == "Yes"
    assert A.answer("Do you speak Spanish?", PERSON, {}, "select", YN)["status"] == "needs_you"  # basic: borderline
    assert A.answer("Do you speak French?", PERSON, {}, "select", YN)["value"] == "No"
    assert A.answer("How many years of Excel experience do you have?", PERSON, {}, "select", ["0-1", "2-4", "5+"])["value"] == "2-4"
    assert A.answer("Do you have experience with QuickBooks?", PERSON, {}, "select", YN)["value"] == "No"
    assert A.answer("Are you able to work Eastern time hours?", PERSON, {}, "select", YN)["value"] == "Yes"


def test_eligibility_employer_checks_and_history():
    assert A.answer("Do you have a valid driver's license?", PERSON, {}, "select", YN)["value"] == "Yes"
    assert A.answer("Do you have a Class 1 licence?", PERSON, {}, "select", YN)["value"] == "No"
    assert A.answer("Have you ever been convicted of a criminal offence?", PERSON, {}, "select", YN)["value"] == "No"
    assert A.answer("Are you bound by a non-compete agreement?", PERSON, {}, "select", YN)["value"] == "No"
    assert A.answer("Do you have relatives working at this company?", PERSON, {}, "select", YN)["value"] == "No"
    assert A.answer("Have you previously worked for Old Clinic?", PERSON, {"company": "Old Clinic"}, "select", YN)["status"] == "needs_you"
    assert A.answer("Have you previously worked for us?", PERSON, {"company": "New Lab"}, "select", YN)["value"] == "No"
    assert A.answer("Are you currently employed?", PERSON, {}, "select", YN)["value"] == "Yes"
    assert A.answer("May we contact your current employer?", PERSON, {}, "select", YN)["value"] == "No"
    assert A.answer("Graduation year", PERSON, {})["value"] == "2021"
    assert A.answer("Are you a Canadian citizen?", PERSON, {}, "select", YN)["value"] == "Yes"
    assert A.answer("Were you referred by a current employee?", PERSON, {}, "select", YN)["value"] == "No"
    assert A.answer("Were you referred by a current employee?", PERSON, {"referrer": "A. Friend"}, "select", YN)["value"] == "Yes"


def test_self_id_reuse_and_rules():
    g = A.answer("Gender", PERSON, {}, "select", ["Man", "Woman", "Non-binary", "Decline to self-identify"])
    assert g["value"] == "Woman"
    v = A.answer("Veteran status", PERSON, {}, "select", ["I am a protected veteran", "I am not a protected veteran", "I don't wish to answer"])
    assert v["value"] == "I am not a protected veteran"
    d = A.answer("Disability status", PERSON, {}, "radio", ["Yes, I have a disability", "No, I do not", "I do not want to answer"])
    assert d["value"] == "I do not want to answer"
    r = A.answer("Race", PERSON, {}, "select", ["White", "Asian", "Black", "Decline to state"])
    assert r["value"] == "Decline to state" and "rule" in r["why"]
    nearest = {**PERSON, "self_id": {**PERSON["self_id"], "nearest_option_rule": "pick_nearest"}}
    assert A.answer("Race", nearest, {}, "select", ["White", "Asian", "Black", "Decline to state"])["status"] == "needs_you"
    assert A.answer("Disability", PERSON, {}, "text")["status"] == "skip"


def test_saved_questions_pack_questions_essays():
    assert A.answer("Are you comfortable with early 6 am starts?", PERSON, {}, "select", YN)["value"] == "Yes"
    pack = load_pack("healthcare-lab")
    r = A.answer("How many blood draws have you completed?", PERSON, {}, "text", pack=pack)
    assert r["value"] == "About 200 supervised"
    assert A.answer("What are you most proud of?", PERSON, {}, "textarea")["value"].startswith("Calming")
    hook = lambda label, answers, ctx: "Drafted text."
    r = A.answer("Describe a time you handled a difficult patient.", PERSON, {}, "textarea", essay_hook=hook)
    assert r["status"] == "draft" and r["value"] == "Drafted text."
    assert A.answer("Why do you want to work here?", PERSON, {}, "textarea", essay_hook=hook)["status"] == "needs_you"
    assert A.answer("Tell us about a project. Please answer without AI.", PERSON, {}, "textarea", essay_hook=hook)["status"] == "needs_you"
    res = A.answer_all([{"label": "Email", "required": True}, {"label": "What is your favourite colour?", "required": True}], PERSON)
    assert res[0]["value"] == "sam@example.com" and A.needs_you(res)


def test_bucket_ranges():
    assert A.bucket(["Less than 1 year", "1-3 years", "More than 3 years"], 0.5) == "Less than 1 year"
    assert A.bucket(["Less than 1 year", "1-3 years", "More than 3 years"], 5) == "More than 3 years"
    assert A.bucket(["0-2", "3-5", "5+"], 6) == "5+"


# ---------------------------------------------------------------- claims

def rec():
    r = Record(name="Sam", titles_held=["Lab Assistant"], field_plain="medical lab support",
               jobs=[Job(employer="Old Clinic (fictional)", title="Lab Assistant", start="06/2021", end="present",
                         results=["Processed about 120 specimens a day (source: daily log)"])],
               education=[{"school": "Example College", "credential": "Diploma, Medical Lab Assistant"}],
               certs=[{"name": "CPR Level C"}], never_mention=["Patient Zed"])
    r.lines = ["Processed about 120 specimens a day (source: daily log)", "Diploma, Medical Lab Assistant", "CPR Level C"]
    return r


FACTS = {"allowed_numbers": [{"value": 98, "means": "first-draw success rate %", "source": "supervisor review"}],
         "years_experience": {"total": 5, "by_skill": {"phlebotomy": 2}},
         "titles_held": ["Lab Assistant"], "credentials": ["CPR Level C"], "never_mention": ["Acme Pharma"],
         "forbidden_claims": ["managed a team", r"\bphd\b"],
         "employer_conflicts": [{"employer": "Rival Labs", "current_employer": "Old Clinic", "rule": "competitor of my employer"}],
         "warn_phrases": ["rockstar"]}


def rules(fs, sev="error"):
    return {f.rule for f in fs if f.severity == sev}


def test_claims_clean_text_passes():
    text = ("As a Lab Assistant at Old Clinic I processed about 120 specimens a day and kept a 98% first-draw rate. "
            "I hold CPR Level C and a diploma from Example College. I have 5 years of experience.")
    fs = claims.check(text, rec(), FACTS, today=__import__("datetime").date(2026, 12, 16), headline="Lab Assistant | Phlebotomy")
    assert not rules(fs), [(f.rule, f.match) for f in fs]


def test_claims_catch_planted_fabrications():
    text = ("I am a Laboratory Supervisor who managed a team of 14. I have 9 years of experience and 4 years of phlebotomy. "
            "I hold an MBA from Harbour University and I am a certified Histotechnologist. Patient Zed and Acme Pharma loved my work. "
            "Studies show 3-5x more callbacks. [Company] is great.")
    fs = claims.check(text, rec(), FACTS, today=__import__("datetime").date(2026, 12, 16), headline="Laboratory Supervisor")
    got = rules(fs)
    for r in ("title", "number", "years", "school", "credential", "never_mention", "forbidden", "unsourced", "placeholder"):
        assert r in got, (r, [(f.rule, f.match) for f in fs])


def test_claims_conflicts_and_employer_claims():
    fs = claims.check("At Old Clinic I processed specimens.", rec(), FACTS, target_company="Rival Labs")
    assert sum(f.rule == "conflict" for f in fs) == 2
    fs = claims.check("I noticed your booking page is missing evening slots.", rec(), FACTS, target_company="Sunny Lab")
    assert "employer_claim" in rules(fs)
    notes = "https://example.com/sunny  The booking page shows no evening slots; missing evening appointments."
    fs = claims.check("I noticed your booking page is missing evening slots.", rec(), FACTS, target_company="Sunny Lab", research=notes)
    assert "employer_claim" not in rules(fs)
    fs = claims.check("Sunny Lab is the fastest growing lab in town.", rec(), FACTS, target_company="Sunny Lab")
    assert "employer_claim" in rules(fs, "warn")
    assert "filler" in rules(claims.check("A rockstar at specimens.", rec(), FACTS), "warn")
    assert claims.summarize(fs)["ok"]


# ---------------------------------------------------------------- packs

ROOT = Path(__file__).resolve().parents[2]
FIELD_KEYS = {"lift_limit", "standing_hours", "heights", "outdoors_heat_cold", "chemicals", "body_fluids_biohazards", "animals",
              "noise", "confined_spaces", "cleanroom", "own_ppe_uniform", "own_tools"}
SCHEMA_KEYS = {"id", "name", "covers", "includes", "title_families", "exclude_titles", "level_signals", "keyword_weights", "licences",
               "screening_questions", "physical", "physical_notes", "schedule_norms", "proof_formats", "channels", "interview_topics",
               "resume_notes"}


@pytest.mark.parametrize("pid", list_packs())
def test_pack_is_valid(pid):
    from callback import yamlite
    path = ROOT / "packs" / "professions" / f"{pid}.yaml"
    raw = yamlite.loads(path.read_text(), force_lite=True)
    if yamlite._yaml is not None:
        assert raw == yamlite._yaml.safe_load(path.read_text()), "the built-in YAML reader and PyYAML disagree"
    assert raw["id"] == pid and set(raw) <= SCHEMA_KEYS, set(raw) - SCHEMA_KEYS
    assert set(raw.get("physical") or []) <= FIELD_KEYS
    text = path.read_text()
    assert not re.search(r"[\w.+-]+@[\w-]+\.\w+|\+?\d[\d\s().-]{8,}\d", text), "no contact details in packs"
    pack = load_pack(pid)
    assert len(pack["title_families"]) >= 3 and pack["exclude_titles"] and pack["licences"] and pack["physical_notes"]
    assert len(pack["screening_questions"]) >= 3 and pack["channels"] and pack["interview_topics"]
    for f in pack["title_families"]:
        assert set(f) <= {"name", "titles", "re"} and f["titles"]
    for l in pack["licences"]:
        assert set(l) <= {"name", "where", "required_for", "re"} and l.get("re"), l
        re.compile(l["re"])
    for q in pack["screening_questions"]:
        assert set(q) == {"key", "ask", "match"}, q
        re.compile(q["match"])
        assert not re.search(r"\b(for example|e\.g\.|such as)\b", q["ask"], re.I), "no example answers in questions"
    for lv in ("entry", "experienced", "lead"):
        assert (pack.get("level_signals") or {}).get(lv)


def test_pack_includes_and_merge():
    combo = load_pack("retail-hospitality")
    names = {f["name"] for f in combo["title_families"]}
    assert {"cashier", "kitchen", "hotel"} <= names and combo["id"] == "retail-hospitality"
    m = merge_packs([load_pack("trades"), load_pack("transport-driving")])
    assert m["id"] == "trades+transport-driving" and len(m["licences"]) > len(load_pack("trades")["licences"])
    assert load_pack("../etc/passwd") == {}
    sc = apply_pack({}, load_pack("security"), level="entry", have_skills=["first aid"], credentials=["Security worker licence"])
    assert any(l["held"] for l in sc["required_licences"])
    assert "first aid" in sc["must_have_skills"] and "cctv" not in sc["must_have_skills"]
