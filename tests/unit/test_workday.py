"""Workday page by page (callback/fill/workday.py): page detection, the record as work-history and education rows,
the multi-page run that stops at a consent box and at Review, and the sign-in page. Synthetic persona and pages."""
from pathlib import Path

import pytest

from conftest import free_port
from callback import build
from callback.fill import workday

FIX = Path(__file__).parent / "fixtures" / "workday"
PORT = free_port()
needs_chrome = pytest.mark.skipif(not build.find_chrome(), reason="needs Chrome")
NOSLEEP = lambda s: None  # noqa: E731


def test_apply_url():
    u = "https://acme.wd5.myworkdayjobs.com/en-US/Careers/job/Denver-CO/Marketing-Ops_R123?source=x"
    assert workday.apply_url(u) == "https://acme.wd5.myworkdayjobs.com/en-US/Careers/job/Denver-CO/Marketing-Ops_R123/apply/applyManually"
    assert workday.apply_url(u.split("?")[0] + "/apply/applyManually") .endswith("/apply/applyManually")
    assert workday.apply_url("https://boards.greenhouse.io/x/jobs/1") == "https://boards.greenhouse.io/x/jobs/1"


@pytest.mark.parametrize("st,step", [
    ({"signin": True}, "sign_in"),
    ({"active": ["My Information"]}, "my_information"),
    ({"active": ["My Experience"]}, "my_experience"),
    ({"heads": ["Application Questions 1 of 2"]}, "application_questions"),
    ({"active": ["Voluntary Disclosures"]}, "voluntary_disclosures"),
    ({"active": ["Self Identify"]}, "self_identify"),
    ({"active": ["Review"]}, "review"),
    ({"start": True}, "start"),
    ({}, "unknown"),
])
def test_step_of(st, step):
    assert workday.step_of(st) == step


def test_rows_from_record(prof):
    jobs = workday.experience_rows(prof.record)
    assert jobs[0]["company"] == "Ridgeway Outdoor Supply" and jobs[0]["current"] and jobs[0]["start"] == ("04", "2022")
    assert jobs[1]["end"] == ("03", "2022") and not jobs[1]["current"]
    assert "estimate until confirmed" not in " ".join(j["description"] for j in jobs)
    assert "(source" not in jobs[0]["description"]
    edu = workday.education_rows(prof.record)
    assert edu[0]["school"] == "Front Range University" and edu[0]["degree"] == "BA" and edu[0]["field"] == "Communication"
    assert edu[0]["end"] == ("05", "2020")
    import re
    assert re.search(workday.degree_regex("BA"), "Bachelor's Degree", re.I)


@pytest.fixture(scope="module")
def browser(tmp_path_factory):
    if not build.find_chrome():
        pytest.skip("needs Chrome")
    from callback import fill
    from callback.fill.cdp import Browser
    proc = fill.launch(PORT, tmp_path_factory.mktemp("profile"), headless=True)
    b = Browser(PORT)
    yield b
    b.close()
    if proc:
        proc.terminate()


def _open(b, name):
    from callback.fill import tabs
    return tabs.open_tab(b, (FIX / name).resolve().as_uri())


def _answer_q1(tab):
    from callback.fill import tabs
    tabs.act(tab, {"t": "text", "label": "HubSpot", "value": "4"}, sleep=NOSLEEP)


@needs_chrome
def test_flow_stops_at_consent_then_review(browser, prof):
    tab = _open(browser, "flow.html")
    item = {"id": "wd1", "company": "Example Co", "country": "US"}
    r = workday.drive(tab, item, prof.answers, prof.record, {"ats": "workday"}, live_pass=_answer_q1, sleep=NOSLEEP)
    assert r["pages"][:4] == ["my_information", "my_experience", "application_questions", "voluntary_disclosures"], r
    assert r["verdict"] == "Needs you" and any("yours to tick" in x for x in r["reasons"])
    assert tab.eval("document.getElementById('terms').checked") is False  # the consent box is never ticked
    # what the experience page got from the record
    assert tab.eval("steps[1].querySelector('[id$=\"--jobTitle\"]').value") == "Marketing Operations Specialist"
    assert tab.eval("steps[1].querySelectorAll('[id$=\"--jobTitle\"]').length") == 2
    assert tab.eval("steps[1].querySelector('[id$=\"--currentlyWorkHere\"]').checked") is True
    assert tab.eval("steps[1].querySelector('[id$=\"--degree\"]').innerText") == "Bachelor's Degree"
    assert tab.eval("steps[1].querySelector('[id$=\"--schoolName\"]').value") == "Front Range University"
    assert tab.eval("steps[2].querySelector('#q1').value") == "4"  # the answer bank knows HubSpot years
    # the person ticks the box; the next run walks on to Review and stops there
    tab.eval("document.getElementById('terms').click()")
    r = workday.drive(tab, item, prof.answers, prof.record, {"ats": "workday"}, sleep=NOSLEEP)
    assert r["step"] == "review" and r["verdict"] == "Just Submit"
    assert tab.eval("document.title") != "SUBMITTED" and tab.review_seen
    tab.close()


@needs_chrome
def test_experience_not_added_twice(browser, prof):
    tab = _open(browser, "flow.html")
    tab.eval("cur = 2; show()")
    workday.fill_experience(tab, prof.record, NOSLEEP)
    workday.fill_experience(tab, prof.record, NOSLEEP)
    assert tab.eval("document.querySelectorAll('[id$=\"--jobTitle\"]').length") == 2
    tab.close()


@needs_chrome
def test_sign_in_page_is_the_persons(browser, prof):
    tab = _open(browser, "signin.html")
    answers = {**prof.answers, "accounts": {"consent": "no"}}
    r = workday.drive(tab, {"id": "wd2", "company": "Example Co"}, answers, prof.record, {"ats": "workday"}, sleep=NOSLEEP)
    assert r["step"] == "sign_in" and r["verdict"] == "Needs you" and "account" in r["reasons"][0]
    assert tab.eval("document.getElementById('p').value") == ""
    tab.close()
