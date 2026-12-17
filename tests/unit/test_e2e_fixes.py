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


# ---------------------------------------------------------------- pass 2 (live run fixes)

def test_titles_lose_requisition_numbers():
    from callback.sources.base import clean_title, make_row
    assert clean_title("Clinical Laboratory Assistant - #2026-12232 (reqID)") == "Clinical Laboratory Assistant"
    assert clean_title("Cook - REQ-004512") == "Cook"
    assert clean_title("RN - 3 West") == "RN - 3 West"
    assert make_row("x", company="A", title="Picker #12345", url="u")["title"] == "Picker"


def test_one_place_entry_with_many_cities_and_title_variants_score():
    from callback.score import _city_names
    assert _city_names(["Ontario: Hamilton, Burlington", "Toronto, ON"]) == ["Hamilton", "Burlington", "Toronto"]
    answers = {"places": {"countries": ["CA"], "regions_cities": ["Ontario: Hamilton, Brampton"], "modes": ["onsite"]}}
    pol = effective_policy({}, {"families": [{"name": "mla", "titles": ["lab assistant"]}]}, answers, [])
    job = {"title": "Clinical Laboratory Assistant", "company": "Co", "location": "Brampton, ON", "country": "CA",
           "description": "", "url": "https://example.com/2"}
    s, why, lane = score_job(job, pol)
    assert s > 0 and lane and "Brampton" in lane


def test_board_place_scope_and_regions_from_places(tmp_path, monkeypatch):
    from callback.sources.boards import place_scope
    assert place_scope("jobbank", "Hamilton, ON") == place_scope("jobbank", "Toronto, ON") == "ON"
    assert place_scope("charityvillage", "Hamilton, ON") == ""
    assert place_scope("findajob", "Salford") == "Salford"
    h, calls = make({"jobbank.gc.ca/jobsearch/jobsearch": JOBBANK_LIST})
    from callback.sources import _board_task
    out: list = []
    _board_task("jobbank", h, ["phlebotomist"], [{"center": "Hamilton, ON", "country": "CA"},
                                                 {"center": "Toronto, ON", "country": "CA"}])(out)
    assert len(calls) == 1
    from callback import cli

    class P:
        answers = {"places": {"regions_cities": ["Ontario: Hamilton, Burlington"]}}
        search = {"places": [{"center": "Seattle, WA"}]}
    assert cli._regions(P()) == ["ON", "WA"]


def test_yaml_keeps_province_and_country_codes_as_text():
    from callback import yamlite
    for lite in (True, False):
        d = yamlite.loads("region: ON\ncountry: NO\nok: yes\nnight: no\n", force_lite=lite)
        assert d == {"region": "ON", "country": "NO", "ok": True, "night": False}


def test_claims_and_ats_accept_plural_forms():
    from callback import ats
    rec = Record(jobs=[Job(employer="Clinic", title="Lab Assistant", duties=["Specimen accessioning and labelling"])],
                 lines=["Specimen accessioning and labelling"])
    found = check("I labelled specimens every shift.", rec, posting="You will label specimens.")
    assert not [f for f in found if f.rule == "posting_only"]
    assert ats.has_term("specimens", "Specimen accessioning") and not ats.has_term("POS", "pos")


def test_cover_rebuilt_from_edited_text_is_checked(tmp_path):
    from callback.build import parts_from_text
    parts = parts_from_text("Name\n\nDear Team,\n\nFirst para\ncontinued.\n\n- one\n- two\n\nLast.\n\nSincerely,\nName\n")
    assert parts["salutation"] == "Dear Team," and parts["closing"] == "Sincerely,"
    assert parts["blocks"] == [{"text": "First para continued."}, {"is_list": True, "items": ["one", "two"]}, {"text": "Last."}]


def test_digest_counts_blank_answers_and_skips_roles_in_progress():
    rows = [{"id": "1", "company": "A", "title": "T", "status": "ready"}]
    text = notify.digest(rows, [{"id": "1", "fit_score": 7, "company": "A", "title": "T"},
                                {"id": "2", "fit_score": 6, "company": "B", "title": "U"}],
                         today=date(2026, 12, 16), blanks=["password manager"])
    assert "1 new matches" in text and "| 2 | 6 | B | U |" in text and "| 1 | 7 |" not in text
    assert "Setup answer left blank: password manager" in text and "1 waiting on you" in text


# ---------------------------------------------------------------- pass 3 (scoring read the posting)

def test_scoring_reads_posting_pay_overnight_level_and_education():
    from callback.profile import load_pack
    from callback.score import OVERNIGHT_RE, job_pay
    assert job_pay({"description": "Shift work required Pay rate: $22.00-$24.50 per hour. Apply now"})[2] == "hour"
    assert OVERNIGHT_RE.search("8:00 p.m. to 4:00 a.m.") and OVERNIGHT_RE.search("7 p.m. to 3 a.m.")
    assert not OVERNIGHT_RE.search("7:00 a.m. to 3:00 p.m.") and not OVERNIGHT_RE.search("3 to 11 p.m.")
    answers = {"goal": {"level": "entry"}, "schedule": {"nights": "no overnights"},
               "places": {"countries": ["CA"], "regions_cities": ["Brampton"], "modes": ["onsite"]}}
    blank_level = {"scoring": {"level": {"under_level": {"re": None, "pts": None}, "over_level": {"re": None, "pts": None}}}}
    pol = effective_policy(blank_level, {"families": [{"name": "mla", "titles": ["lab assistant"]}]}, answers, [],
                           pack=load_pack("healthcare-lab"), credentials=["Medical Laboratory Assistant Certificate"])
    base = {"company": "Co", "location": "Brampton, ON", "country": "CA", "url": "https://example.com/3"}
    _, why, _ = score_job({**base, "title": "Team Lead - Clinical Laboratory Assistant", "description": ""}, pol)
    assert "above your level" in why and "right level" not in why
    _, why, _ = score_job({**base, "title": "Laboratory Assistant", "description": "Shift: 8 p.m. to 4 a.m. "
                           "Requires a medical laboratory assistant certificate."}, pol)
    assert any("overnight" in w for w in why) and not any("not in your record" in w for w in why)
