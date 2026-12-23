"""Shapes found on real application forms (Greenhouse, Ashby, Teamtailor, Pinpoint, BambooHR), rebuilt here with made-up content. Skipped without Chrome."""
import re
from pathlib import Path

import pytest

from conftest import headless
from callback import answers as A
from callback import build
from callback.fill import apply, guard, page, quirks, tabs

FIX = Path(__file__).parent / "fixtures" / "tabs"
needs_chrome = pytest.mark.skipif(not build.find_chrome(), reason="needs Chrome")
ANS = {"identity": {"legal_name": "Sam Example"}, "eligibility": {}}


@pytest.fixture(scope="module")
def browser(tmp_path_factory):
    with headless(tmp_path_factory.mktemp("profile")) as b:
        yield b


@pytest.fixture
def shapes(browser):
    t = tabs.open_tab(browser, (FIX / "shapes.html").resolve().as_uri())
    yield t
    t.close()


def row(tab, rx):
    return next(r for r in page.read(tab) if re.search(rx, page.question(r), re.I))


@needs_chrome
def test_each_field_gets_its_own_question(shapes):
    rows = {page.question(r): r for r in page.read(shapes)}
    assert set(rows) == {"Town", "Address Line 2", "Are you legally authorized to work in the country where this job is based?", "(Required) Allow us to process your personal information.",
                         "Date of Birth", "Shirt size", "Do you have a valid licence?*", "Phone", "SMS", "WhatsApp", "First name*", "Resume/CV*", "State", "Date Available", "Cover letter .pdf only", "Country*", "Where do you plan on working from?*"}  # no cookie switch, no language menu, no "Attach | Dropbox" question
    need = {q for q, r in rows.items() if r["required"]}
    assert "Address Line 2" not in need and "SMS" not in need and {"Town", "Phone", "First name*", "Resume/CV*"} <= need
    assert rows["Are you legally authorized to work in the country where this job is based?"]["options"] == ["Yes", "No"]
    assert rows["Resume/CV*"]["kind"] == "file" and rows["Do you have a valid licence?*"]["required"]
    assert rows["State"]["required"] and rows["State"]["kind"] == "listbox" and not rows["State"]["value"]
    assert rows["Date Available"]["mask"] == "mm/dd/yyyy" and not rows["Date Available"]["value"]
    assert not rows["Do you have a valid licence?*"]["section"]  # its own legend is not a section
    assert rows["Shirt size"]["options"] == ["Small", "Large"] and not rows["Shirt size"]["value"]  # "Select..." is no choice


@needs_chrome
def test_a_choice_deep_in_a_long_list_is_the_one_pressed(shapes):
    r = row(shapes, "country\\*")
    assert page.put(shapes, r, "United States +1") == "ok"
    assert row(shapes, "country\\*")["value"] == "United States +1"
    r = row(shapes, "working from")
    assert page.put(shapes, r, "Denver, Colorado") == "ok"
    assert row(shapes, "working from")["value"] == "Denver, Colorado, United States"
    assert not shapes.eval("window.SUBMITTED")


@needs_chrome
def test_a_choice_that_something_covers_is_not_pressed(shapes):
    shapes.eval("document.body.insertAdjacentHTML('beforeend', '<div style=\"position:fixed;inset:0;z-index:99\" onclick=\"window.COVER=1\"></div>')")
    fr = tabs.frames(shapes)[0]
    fr.eval("document.getElementById('country').closest('.select__control').dispatchEvent(new MouseEvent('mousedown', {bubbles: true}))")
    o = next(o for o in fr.lib("options") if o["text"] == "United States +1")
    assert tabs.press_option(shapes, fr, o, sleep=lambda s: None) is False and not shapes.eval("window.COVER")


@needs_chrome
def test_under_a_cookie_window_nothing_presses_the_window(shapes):
    shapes.eval("document.body.insertAdjacentHTML('beforeend', '<div id=\"cookie-wall\" style=\"position:fixed;inset:0;z-index:99\" onclick=\"window.COVER=1\"><button>Accept all cookies</button></div>')")
    r = row(shapes, "legally authorized")
    assert page.put(shapes, r, "Yes") == "ok" and row(shapes, "legally authorized")["value"] == "Yes"
    assert page.put(shapes, row(shapes, "country\\*"), "United States +1").startswith("covered")
    assert not shapes.eval("window.COVER")
    s = page.summary([{"label": "Country*", "do": "fill", "value": "United States", "shown": "", "ok": False, "required": True, "result": tabs.COVERED}])
    assert "close it, then run this again" in s["failed"][0]


@needs_chrome
def test_a_posting_is_not_a_form_and_its_opener_is_pressed_once(browser):
    t = tabs.open_tab(browser, (FIX / "posting.html").resolve().as_uri())
    try:
        assert apply.posting_only(t)
        assert not apply.to_form(t, {"open_button": "^nothing like it$"}) and not t.eval("window.OPENED")
        assert not apply.to_form(t, {}), "a system that is not known to open its form this way: the button is the person's"
        assert apply.to_form(t, {"open_button": quirks.load()["bamboohr"]["open_button"]})
        assert not apply.posting_only(t) and t.eval("window.OPENED") == 1
        assert tabs.frames(t)[0].lib("openButton", "^submit application$") is None, "a form is on the page: nothing may be pressed"
        assert t.eval("window.OPENED") == 1 and not t.eval("window.SUBMITTED")
    finally:
        t.close()


@needs_chrome
def test_a_posting_drawn_late_is_waited_for(browser):
    t = tabs.open_tab(browser, (FIX / "posting.html").resolve().as_uri())
    try:
        t.eval("(() => { const b = document.getElementById('open'); const p = b.parentNode, n = b.nextSibling; b.remove(); setTimeout(() => p.insertBefore(b, n), 1200); })()")
        assert apply.to_form(t, {"open_button": "^apply for this job$"}) and t.eval("window.OPENED") == 1
    finally:
        t.close()


@needs_chrome
def test_a_page_with_nothing_filled_is_never_ready_to_submit(browser, prof, me):
    t = tabs.open_tab(browser, (FIX / "posting.html").resolve().as_uri())
    try:
        t.eval("document.getElementById('open').textContent = 'Submit'")
        res = apply.fill_role(t, {"id": "1", "company": "Example Co", "title": "Clerk", "country": "US", "apply_url": t.url()}, prof, me, {}, mode="agent", sleep=lambda s: None)
        assert res["verdict"] == apply.NEEDS and "may not be the application form" in res["reasons"][0]
    finally:
        t.close()


def test_the_opener_must_be_a_plain_button():
    guard.check_open({"tag": "button", "type": "button"})
    for d in (None, {"tag": "button", "type": "submit"}, {"tag": "a", "type": ""}):
        with pytest.raises(guard.SubmitRefused):
            guard.check_open(d)


def test_form_address_of_a_posting():
    q = quirks.load()["teamtailor"]
    assert quirks.form_url("https://example.teamtailor.com/jobs/123-clerk?x=1", q) == "https://example.teamtailor.com/jobs/123-clerk/applications/new"
    assert quirks.form_url("https://example.teamtailor.com/en-GB/jobs/123-clerk", q) == "https://example.teamtailor.com/en-GB/jobs/123-clerk/applications/new"
    assert quirks.form_url("https://example.teamtailor.com/jobs/123-clerk/applications/new", q) is None
    assert quirks.form_url("https://example.com/", {}) is None


def test_our_own_miss_is_said_again_on_the_next_run(prof, me):
    f = page.Filler(None, {"company": "Example Co", "country": "US"}, prof, me, mode="agent", failed={"Country*": "Vanuatu +678"}, keep=True)
    r = {"label": "Country*", "kind": "select", "options": ["United States", "Vanuatu +678"], "value": "Vanuatu +678", "required": True, "frame": 0}
    assert f._decide(r, {"country": "US"})["do"] == "fill"  # not "already filled"
    assert f._decide({**r, "value": "Canada", "options": ["United States", "Canada"]}, {"country": "US"})["do"] == "keep"  # the person changed it
    s = page.summary([{"label": "Country*", "do": "fill", "value": "United States", "shown": "Vanuatu +678", "ok": False, "required": False}])
    assert s["failed"] == ["Country*: the page shows 'Vanuatu +678' instead: change it; the answer is 'United States'"]


def test_a_date_box_gets_no_words(prof):
    r = {"label": "Date Available", "kind": "text", "value": "", "mask": "mm/dd/yyyy", "required": False}
    assert page.decide(r, prof.answers, {})["do"] in ("live", "skip", "ask")
    assert page.decide({**r, "mask": None}, prof.answers, {})["value"] == "3 weeks after offer"


@needs_chrome
def test_an_upload_box_that_goes_away_stays_in_the_report(shapes, prof, me, tmp_path):
    pdf = tmp_path / "K-Resume.pdf"
    pdf.write_bytes(b"%PDF")
    shapes.eval("""document.getElementById('resume').addEventListener('change', (e) => { const b = e.target.closest('.field-wrapper'); const n = e.target.files[0].name; b.className = ''; b.innerHTML = '<span>' + n + '</span>'; })""")
    f = page.Filler(shapes, {"company": "Example Co", "country": "US", "files": {"resume": str(pdf)}}, prof, me, mode="agent", sleep=lambda s: None)
    f.page()
    up = next(x for x in f.fields.values() if x["label"] == "Resume/CV*")
    assert not up["gone"] and page.state(up) == "ok" and up["shown"] == "K-Resume.pdf"


@needs_chrome
def test_a_site_that_missed_the_file_is_told_again(shapes, tmp_path):
    pdf = tmp_path / "K-Resume.pdf"
    pdf.write_bytes(b"%PDF")
    shapes.eval("""setTimeout(() => document.getElementById('resume').addEventListener('change', (e) => { window.HEARD = (window.HEARD || 0) + 1; document.getElementById('up').insertAdjacentHTML('afterend', '<p>' + e.target.files[0].name + '</p>'); }), 2500)""")
    r = row(shapes, "resume")
    assert page.put(shapes, r, str(pdf)) == "ok" and shapes.eval("window.HEARD") == 1 and not r.get("unseen")
    r = row(shapes, "cover letter")
    assert page.put(shapes, r, str(tmp_path / "K-Resume.pdf")) == "ok"


def test_a_dropped_upload_is_tried_again_and_never_swapped(prof, me, tmp_path):
    files = {k: str(tmp_path / f"{k}.pdf") for k in ("resume", "cover")}
    for p in files.values():
        Path(p).write_bytes(b"%PDF")
    f = page.Filler(None, {"company": "Example Co", "files": files}, prof, me, mode="agent")
    r = {"label": "2. Profile", "kind": "file", "value": "", "required": True, "frame": 0}
    d = f._decide(r, {})
    assert d["value"] == files["resume"]
    f.fields[page.key_of(r)] = {**d, "asked": d["value"], "tries": 1}
    assert f._decide(r, {})["value"] == files["resume"]
    s = page.summary([{**d, "label": "Resume", "ok": False, "required": True, "shown": ""}])
    assert s["failed"] == ["Resume: the page does not show the file; check it, and attach resume.pdf yourself if it is missing"]


def test_a_choice_shown_in_short_counts_only_when_it_was_pressed():
    r = {"kind": "combobox", "value": "+1"}
    assert page.holds(r, {"value": "United States +1", "result": "ok", "picked": True})
    assert not page.holds(r, {"value": "United States +1"})  # the site's own preset: +1 is Canada too
    assert not page.holds({**r, "value": "+678"}, {"value": "United States +1", "result": "ok", "picked": True})


def test_declining_race_does_not_take_back_the_answer_before_it(prof):
    race = {"label": "Please identify your race", "kind": "combobox", "options": ["Asian", "White", "Decline To Self Identify"], "value": "", "required": False}
    d = page.decide(race, prof.answers, {"country": "US"})
    assert d["value"] == "Decline To Self Identify"
    assert page.undoes(race, d, [race, {"label": "Are you Hispanic/Latino?", "value": "No"}])
    assert not page.undoes(race, d, [race]) and not page.undoes({**race, "required": True}, d, [race, {"label": "Are you Hispanic/Latino?"}])


def test_i_currently_work_here_is_ticked_not_typed(prof):
    r = {"label": "I currently work here", "kind": "checkbox", "options": ["I currently work here"], "section": "Work experience 1", "value": "", "block": 0}
    assert page.decide(r, prof.answers, {}, prof.record)["value"] is True
    assert page.decide({**r, "block": 1}, prof.answers, {}, prof.record)["do"] == "skip"  # an earlier job


# ---------------------------------------------------------------- the answers

def ans(prof, q, kind="radio", opts=("Yes", "No"), **ctx):
    return A.answer(q, prof.answers, {"country": "US", "company": "Acme Doors", **ctx}, kind, list(opts) if opts else None)


def test_working_for_this_employer_is_not_having_a_job(prof):
    for q in ("Are you currently employed by Acme Doors?", "Are you currently working for Acme Doors?", "Are you a previous employee of Acme Doors?*", "Are you a previous Acme Employee?*"):
        assert ans(prof, q)["value"] == "No", q
    for q in ("Are you currently employed?", "Are you currently employed by another company?"):
        assert ans(prof, q)["value"] == "Yes", q
    assert ans(prof, "Are you currently employed by Ridgeway?")["status"] == "needs_you"  # an employer of the record


def test_permission_and_sponsorship_in_one_list(prof):
    opts = ["Yes, no restriction.", "Yes, but I will need sponsorship in the future.", "No, I need sponsorship now."]
    q = "Are you legally authorised to work full-time in the country where this job is based?*"
    assert ans(prof, q, "select", opts)["value"] == opts[0]
    need = {**prof.answers, "eligibility": {}}
    assert A.answer(q, need, {"country": "US"}, "select", opts)["status"] == "needs_you"


def test_where_you_found_it_is_never_a_guess_at_another_place(prof):
    q = "How did you hear about this opportunity?*"
    assert ans(prof, q, "select", ["LinkedIn", "School job board", "Acme's Careers Page", "Other"])["value"] == "Acme's Careers Page"
    assert ans(prof, q, "select", ["LinkedIn", "School job board", "Other"])["value"] == "Other"
    assert ans(prof, q, "select", ["Campus fair", "Online job board", "Other"], source_label="Remote board (job board)")["value"] == "Online job board"


def test_small_ones(prof):
    assert ans(prof, "Postcode", "text", None)["value"] == ans(prof, "ZIP", "text", None)["value"]
    for q in ("SMS", "WhatsApp"):
        assert ans(prof, q, "radio", [f"Yes - I consent to receiving {q} messages", f"No - I do not consent to receiving {q} messages"])["value"].startswith("No")
    assert ans(prof, "Race", "select", ["Asian", "White", "No Response"])["value"] == "No Response"
    assert guard.consent_question("(Required) Allow us to process your personal information.")


# ---- the second set: found on forms nobody had looked at before the first fill

@pytest.fixture
def shapes2(browser):
    t = tabs.open_tab(browser, (FIX / "shapes2.html").resolve().as_uri())
    yield t
    t.close()


@needs_chrome
def test_yes_no_buttons_with_a_hidden_checkbox_are_one_choice(shapes2):
    r = row(shapes2, "sponsorship")
    assert r["kind"] == "pills" and r["options"] == ["Yes", "No"] and r["required"] and not r["value"]
    assert len([x for x in page.read(shapes2) if "sponsorship" in page.question(x)]) == 1
    assert page.put(shapes2, r, "No") == "ok" and row(shapes2, "sponsorship")["value"] == "No"


@needs_chrome
def test_tick_all_that_apply_is_one_required_question(shapes2):
    r = row(shapes2, "other shifts")
    assert r["kind"] == "checkbox" and r["options"] == ["Day 6-4", "Night 4-2", "Weekend"] and r["required"]
    assert page.put(shapes2, r, ["Day 6-4", "Weekend"]) == "ok" and row(shapes2, "other shifts")["value"] == "Day 6-4 | Weekend"
    apart = [x for x in page.read(shapes2) if x["kind"] == "checkbox" and len(x["options"]) == 1]
    assert [x["options"][0] for x in apart] == ["I agree to the terms", "Send me the newsletter"]


@needs_chrome
def test_an_optional_box_does_not_take_the_mark_of_the_upload_above_it(shapes2, prof, me, tmp_path):
    pdf = tmp_path / "resume.pdf"
    pdf.write_bytes(b"%PDF-1.4\n" + b"0" * 500)
    assert row(shapes2, "resume")["required"] and not row(shapes2, "summary")["required"]
    f = page.Filler(shapes2, {"id": "1", "company": "Example Co", "title": "Role", "country": "US", "files": {"resume": str(pdf)}}, prof, me, mode="agent")
    f.page()
    assert not row(shapes2, "summary")["required"]
    up = next(x for x in f.fields.values() if x["kind"] == "file")
    assert page.state(up) == "ok" and up["shown"] == "resume.pdf", "the file's name is what the next run looks for on the page"


@needs_chrome
def test_an_upload_that_shows_its_name_late_stays_in_the_report(shapes2, prof, me, tmp_path):
    pdf = tmp_path / "resume.pdf"
    pdf.write_bytes(b"%PDF-1.4\n" + b"0" * 500)
    shapes2.eval("window.took = (i) => { const n = i.files[0].name, u = document.getElementById('up'); u.innerHTML = 'Uploading'; setTimeout(() => { u.innerHTML = '<a>' + n + '</a>'; }, 4000); }; 1")
    f = page.Filler(shapes2, {"id": "1", "company": "Example Co", "title": "Role", "country": "US", "files": {"resume": str(pdf)}}, prof, me, mode="agent")
    f.page()
    up = next(x for x in f.fields.values() if x["kind"] == "file")
    assert not up["gone"] and page.state(up) == "ok" and up["shown"] == "resume.pdf" and not f.notes


@needs_chrome
def test_headings_name_the_questions_of_a_form_without_labels(browser, prof, me, tmp_path):
    pdf = tmp_path / "resume.pdf"
    pdf.write_bytes(b"%PDF-1.4\n" + b"0" * 500)
    t = tabs.open_tab(browser, (FIX / "shapes3.html").resolve().as_uri())
    try:
        rows = {page.question(r): r for r in page.read(t)}
        assert {"Upload Resume*", "Full Name*", "Address*", "Experience Summary", "Were you referred by someone here?*", "If yes, please provide the employee's name:", "email2", "phone2"} <= set(rows), list(rows)
        assert {q for q, r in rows.items() if r["required"]} == {"Upload Resume*", "Full Name*", "Address*", "Were you referred by someone here?*"}
        assert rows["Were you referred by someone here?*"]["options"] == ["Yes", "No"] and "" not in rows
        f = page.Filler(t, {"id": "1", "company": "Example Co", "title": "Role", "country": "US", "files": {"resume": str(pdf)}}, prof, me, mode="agent")
        f.page()
        got = {page.question(r): r["value"] for r in page.read(t)}
        assert got["Upload Resume*"] == "resume.pdf" and got["Were you referred by someone here?*"] == "No"
        assert got["Address*"].count(",") >= 2, "one address box: street, town and region, not the street alone"
        assert not t.eval("window.SUBMITTED")
    finally:
        t.close()


@needs_chrome
def test_the_wording_of_the_way_to_the_form(browser):
    t = tabs.open_tab(browser, "about:blank")
    try:
        for text, ok in (("Apply To Position", True), ("Apply for this job", True), ("Apply for the role online", True), ("Apply Now", True), ("Apply Using LinkedIn", False), ("Apply with Indeed", False), ("Apply filters", False), ("How to apply", False)):
            t.eval(f"document.body.innerHTML = '<a href=\"https://jobs.example/form\">{text}</a>'")
            assert bool(tabs.frames(t)[0].lib("applyLink")) is ok, text
    finally:
        t.close()


@needs_chrome
def test_a_page_without_its_own_styles_is_said_so_and_not_filled(browser, prof, me, tmp_path):
    p = tmp_path / "bare.html"
    p.write_text("<!doctype html><link rel=stylesheet href='gone.css'><script src='gone.js'></script><form><label for=n>Full name</label><input id=n></form><button>Submit application</button>")
    t = tabs.open_tab(browser, p.as_uri())
    try:
        r = apply.fill_role(t, {"id": "1", "company": "Example Co", "title": "Role", "country": "US"}, prof, me, {}, mode="agent", sleep=lambda s: None)
        assert r["kind"] == "bare_page" and "without its own styles" in r["reasons"][0] and not t.eval("document.getElementById('n').value")
        (tmp_path / "gone.js").write_text("1")
        assert not apply.bare(t, sleep=lambda s: None), "a missing style file alone does not stop a form"
        (tmp_path / "gone.js").unlink()
        (tmp_path / "gone.css").write_text("body{color:black}")
        assert not apply.bare(t, sleep=lambda s: None)
    finally:
        t.close()


def test_a_frame_that_does_not_answer_is_waited_for_once():
    from callback.fill.cdp import CDPError
    waits = []

    class B:
        def call(self, method, params, session, timeout):
            waits.append(timeout)
            raise CDPError(f"{method}: timed out")

    class T:
        b = B()
    fr = tabs.Frame(T(), "s", None, "https://other.example/", ("f",))
    for _ in range(3):
        with pytest.raises(CDPError):
            fr.eval("1")
    assert waits == [30, 2, 2]
    assert tabs.CHECK_FRAME.search("https://captcha-assets.example/captcha/v1/x") and tabs.CHECK_FRAME.search("https://challenges.cloudflare.com/turnstile/v0/x")
    assert not tabs.CHECK_FRAME.search("https://jobs.example/apply/form")


def test_words_said_to_the_person(prof):
    q = "Our busy period is the last week of November, where availability is required. Please confirm that you have availability during these dates."
    assert A.answer(q, prof.answers, {}, "radio", ["Yes", "No"])["status"] == "needs_you"
    assert A.answer("Please confirm that you have read the terms", prof.answers, {}, "checkbox")["status"] == "never_tick"
    assert A.answer("What location is your top preference?", prof.answers, {}, "select", ["Denver", "Chicago"])["why"] == "this choice is yours"
    assert quirks.form_url("https://x.recruitee.com/l/en/o/some-job?a=1", quirks.load()["recruitee"]) == "https://x.recruitee.com/l/en/o/some-job/c/new"


def test_availability_and_terms_in_one_question_is_a_consent():
    from callback.answers import classify
    for q in ("Please confirm that you are available to work weekends and agree to the terms and conditions",
              "I certify that the above is true. Please confirm you are available on weekends",
              "Please confirm you are able to work and consent to a background check",
              "By ticking this box you confirm you are free to work and acknowledge the privacy policy"):
        for kind, options in (("checkbox", [q]), ("radio", ["Yes", "No"])):
            assert classify(q, kind, options)[0] == "consent", (q, kind)
    assert classify("Please confirm that you have availability on these dates", "radio", ["Yes", "No"])[0] != "consent"
