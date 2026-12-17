"""Fixes from the live end-to-end run (tests/E2E-REPORT.md). Offline, synthetic data only."""
from datetime import date

from _fakehttp import make

from callback import notify, ui
from callback.claims import check
from callback.fill import routes
from callback.profile import Job, Record
from callback.score import effective_policy, score_job
from callback.sources import DETAIL_FAMILIES, enrich
from callback.sources.boards import detail_jobbank, fetch_board

JOBBANK_LIST = """<article id="article-111" class="resultJobItem"><span class="noctitle">phlebotomist</span>
<ul><li class="business">Example Clinic</li><li class="location">Location Mississauga (ON)</li>
<li class="salary">Salary $18.00 to $21.00 hourly</li><li class="date">November 28, 2026</li></ul></article>"""
JOBBANK_PAGE = """<h2 class="subtitle">Job details</h2><span class="hidden" property="description">*Job description:*
Collect blood samples &amp; label them.</span><div>other</div>"""


def test_jobbank_sends_province_filter_and_reads_detail_page():
    h, calls = make({"jobbank.gc.ca/jobsearch/jobsearch": JOBBANK_LIST, "jobposting/111": JOBBANK_PAGE})
    rows = fetch_board("jobbank", h, term="phlebotomist", place="Hamilton, ON")
    assert rows and "fprov=ON" in calls[0][1]
    assert "jobbank" in DETAIL_FAMILIES
    assert enrich(rows, h, 3) == 1
    assert "Collect blood samples & label them." in rows[0]["description"]
    assert detail_jobbank("<p>no description</p>") == ""


def test_hourly_policy_floor_is_compared_as_yearly():
    answers = {"places": {"countries": ["CA"], "regions_cities": ["Mississauga"], "modes": ["onsite"]}}
    pol = effective_policy({"scoring": {"pay": {"below_floor": "drop", "floors": {"CAD": 22}}}},
                           {"families": [{"name": "lab", "titles": ["phlebotomist"]}]}, answers, [])
    job = {"title": "Phlebotomist", "company": "Co", "location": "Mississauga (ON)", "country": "CA",
           "pay": "$18.00 to $21.00 hourly", "description": "", "url": "https://example.com/1"}
    s, why, _ = score_job(job, pol)
    assert s == -1 and "pay below your floor" in why[0]
    s2, why2, _ = score_job({**job, "pay": "$24.00 hourly"}, pol)
    assert s2 > 0 and "pay at or above your floor" in why2


def test_cover_boilerplate_words_are_not_posting_only():
    rec = Record(jobs=[Job(employer="Clinic", title="Lab Assistant", duties=["Venipuncture on adults"])])
    found = check("I would welcome a conversation about the role.", rec,
                  posting="Candidates would ideally welcome a fast pace.")
    assert not [f for f in found if f.rule == "posting_only"]


ANSWERS = {"identity": {"legal_name": "Sam Example", "preferred_name": "Sam", "email": "sam@example.com"},
           "history": [{"title": "Cashier", "employer": "Corner Shop", "end": "2026-01"}]}
JOB = {"title": "Stock Associate", "company": "Example Store", "location": "Hamilton, ON", "url": "https://example.com/j"}


def test_walk_in_kit_is_in_person_and_sheet_names_the_route(tmp_path):
    kit = routes.walk_in_kit(ANSWERS, JOB)
    assert "I'm here about the Stock Associate job" in kit and "calling" not in kit
    assert "I'm calling about" in routes.phone_script(ANSWERS, JOB)
    paths = routes.write_kit(ANSWERS, JOB, tmp_path, route="walk_in", guidance="step_by_step")
    sheet = paths[0].read_text()
    assert "- Route: walk in" in sheet and "press Submit yourself" not in sheet


def test_digest_numbers_matches_and_notify_dry_run_sends_nothing(monkeypatch):
    text = notify.digest([], [{"id": "7", "fit_score": 8, "company": "A", "title": "T"}], today=date(2026, 12, 16))
    assert "| 7 | 8 | A | T |" in text
    for k in ("CALLBACK_NTFY_TOPIC", "CALLBACK_SMTP_HOST"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(notify, "secret", lambda name: None)
    rows = notify.dry_run(text, ["email", "phone", "whatsapp"])
    assert rows[0][0] == "file"
    assert ["email", "no", "nothing (not set up)"] in rows and ["ntfy", "no", "nothing (not set up)"] in rows
    assert ["whatsapp", "no", "unknown channel"] in rows


def test_unready_pack_needs_you_not_ready_to_send():
    items = ui.open_items([{"id": "5", "company": "A", "title": "T", "status": "packed"}], today=date(2026, 12, 16))
    assert items[0]["Area"] == "Needs you" and "claims.md" in items[0]["Item"] and "tailor 5" in items[0]["Do this"]
    state = {k: True for k, *_ in ui.SETUP}
    state["doctor"] = False  # the one-minute step
    assert "1 minute of setup left" in ui.setup_guide(state, "step_by_step")
