"""A question answered once is used again only for the same question with the same meaning."""
from datetime import date

import pytest

from callback import answers as A
from callback import yamlite

SAVED = "Do you have experience with Marketo?"


@pytest.mark.parametrize("a,b,same", [
    (SAVED, "do you have experience with marketo", True),
    ("Do you have a driver's licence?", "Do you have a driver's license? *", True),
    ("Are you authorized to work in the U.S.?", "Are you authorized to work in the United States?", True),
    ("Can't you travel?", "Can you not travel?", False),                 # word order can turn a question round
    (SAVED, "Do you not have experience with Marketo?", False),
    (SAVED, "Do you have experience with Marketo or HubSpot?", False),
    ("Can you lift 50 pounds?", "Can you lift 75 pounds?", False),
    ("Can you travel 1.5 days a week?", "Can you travel 15 days a week?", False),
    ("Are you authorized to work in Canada?", "Are you authorized to work in the UK?", False),
    ("Are you available to start in March?", "Are you available to start in May?", False),
    ("Do you use C++?", "Do you use C#?", False),
    ("Do you use C++?", "Do you use C?", False),
    ("Are you able to work with US citizens only projects?", "Are you able to work with us citizens only projects?", True),
])
def test_same_question(a, b, same):
    assert A.same_question(a, b) is same


def ans(**kw):
    return {"new_questions": [{"question": SAVED, "answer": "No", "at": "2026-12-01", "company": "First Co (fictional)", **kw}]}


def test_reused_with_where_it_came_from():
    r = A.answer(SAVED, ans(), {"company": "Other", "country": "US"}, "radio", ["Yes", "No"])
    assert (r["status"], r["value"]) == ("answered", "No")
    assert "2026-12-01" in r["why"] and "First Co" in r["why"]


def test_not_reused_for_the_opposite_question():
    r = A.answer("Do you not have experience with Marketo?", ans(), {"company": "Other"}, "radio", ["Yes", "No"])
    assert r["status"] == "needs_you"


def test_company_and_role_questions_stay_there():
    q = "Have you ever worked with our team?"
    a = {"new_questions": [{"question": q, "answer": "No", "at": "2026-12-01", "company": "First Co", "role": "3", "scope": A.scope_of(q)}]}
    assert A.saved_answer(a, q, {"company": "First Co"}) and not A.saved_answer(a, q, {"company": "Second Co"})
    q = "Are you comfortable with the pay for this role?"
    a = {"new_questions": [{"question": q, "answer": "Yes", "at": "2026-12-01", "company": "First Co", "role": "3", "scope": A.scope_of(q)}]}
    assert A.saved_answer(a, q, {"company": "First Co", "id": "3"}) and not A.saved_answer(a, q, {"company": "First Co", "id": "4"})


def test_country_answers_stay_in_the_country():
    q = "Are you eligible to work in the country of this job?"
    a = {"new_questions": [{"question": q, "answer": "Yes", "at": "2026-12-01", "country": "US", "scope": "country"}]}
    assert A.saved_answer(a, q, {"country": "United States"}) and not A.saved_answer(a, q, {"country": "CA"})


def test_answers_about_now_go_stale():
    q = "Are you currently available for interviews?"
    a = {"new_questions": [{"question": q, "answer": "Yes", "at": "2026-08-01"}]}
    assert not A.saved_answer(a, q, {}, date(2026, 12, 21)) and A.saved_answer(a, q, {}, date(2026, 8, 20))
    q = "What date can you start?"
    a = {"new_questions": [{"question": q, "answer": "2026-12-01", "at": "2026-11-28"}]}
    assert not A.saved_answer(a, q, {}, date(2026, 12, 21))


def test_a_saved_no_is_never_no_preference():
    assert A.pick_option(["No preference", "Yes"], "No") is None
    assert A.pick_option(["Yes, with sponsorship", "Yes, without sponsorship", "No"], True) is None
    assert A.pick_option(["South Asian", "East Asian"], "Asian") is None


def test_save_answers(tmp_path):
    p = tmp_path / "answers.yaml"
    p.write_text("# mine\nidentity:\n  legal_name: Jordan Pike  # keep\n", encoding="utf-8")
    A.save_answers(p, [{"question": SAVED, "answer": "No", "company": "First Co", "country": "US", "role": "3"}, {"question": "Gender", "answer": "Woman"}], date(2026, 12, 21))
    A.save_answers(p, [{"question": "Do you have experience with Marketo", "answer": "Yes", "company": "Second Co", "role": "4"}], date(2026, 12, 22))
    d = yamlite.load_file(p)
    assert "# keep" in p.read_text() and len(d["new_questions"]) == 1
    q = d["new_questions"][0]
    assert (q["answer"], str(q["at"]), q["company"], q["scope"]) in (("Yes", "2026-12-22", "Second Co", "any"), (True, "2026-12-22", "Second Co", "any"))
    assert d["self_id"]["gender"] == "Woman"


# questions read on real public forms whose first answers were wrong
@pytest.mark.parametrize("q,kind,options,value", [
    ("What is the zip code of your primary residence?", "text", None, "80000"),
    ("Preferred First Name", "text", None, "Jordan"),
    ("Country", "select", ["Canada", "United States of America"], "United States of America"),
    ("Are you a family member of a current employee? This includes full-time staff.", "radio", ["Yes", "No"], None),
    ("If you previously worked here, provide your employee ID", "text", None, None),
    ("What is the address from which you plan on working? If you would need to relocate, say so.", "text", None, None),
    ("Do you require relocation assistance?", "radio", ["Yes", "No"], None),
    ("Are you local to Denver or open to relocating?", "radio", ["Yes", "No"], None),
])
def test_real_question_wording(prof, q, kind, options, value):
    r = A.answer(q, prof.answers, {"company": "Example Co", "country": "US"}, kind, options)
    assert (r["value"] if r["status"] == "answered" else None) == value
