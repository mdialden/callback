"""The tabs method (callback/fill/tabs.py) against local pages in a headless Chrome. Skipped without Chrome.

Covers: a new page in the default context, the field dump (required, empty, masked passwords), set-by-label for
text / react-select combo / native select / radio / checkbox / pills / files, the consent and signature refusals,
Workday-style listbox buttons, the review-step navigation rule (the Indeed lesson), the Indeed resume check, and a
cross-site iframe (out-of-process frame) filled from the top page.
"""
import http.server
import threading
from functools import partial
from pathlib import Path

import pytest

from conftest import free_port
from callback import build
from callback.fill import guard

FIX = Path(__file__).parent / "fixtures" / "tabs"
PORT = free_port()
needs_chrome = pytest.mark.skipif(not build.find_chrome(), reason="needs Chrome")
NOSLEEP = lambda s: None  # noqa: E731


@pytest.fixture(scope="module")
def browser(tmp_path_factory):
    from callback import fill
    from callback.fill.cdp import Browser
    proc = fill.launch(PORT, tmp_path_factory.mktemp("profile"), headless=True)
    b = Browser(PORT)
    yield b
    b.close()
    if proc:
        proc.terminate()


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    root = tmp_path_factory.mktemp("site")
    for f in FIX.iterdir():
        root.joinpath(f.name).write_text(f.read_text(encoding="utf-8"), encoding="utf-8")
    handler = partial(http.server.SimpleHTTPRequestHandler, directory=str(root))
    handler.log_message = lambda *a, **k: None
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    port = srv.server_address[1]
    outer = root / "outer.html"
    outer.write_text(outer.read_text().replace("INNER", f"http://localhost:{port}/inner.html"))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{port}"
    srv.shutdown()


def _open(browser, name):
    from callback.fill import tabs
    return tabs.open_tab(browser, (FIX / name).resolve().as_uri())


def _row(rows, rx):
    import re
    return next(r for r in rows if re.search(rx, r.get("label") or "", re.I))


# ---------------------------------------------------------------- pure guard rules (no browser)

def test_guard_answers():
    with pytest.raises(guard.SubmitRefused):
        guard.check_answer("I acknowledge the privacy policy", "checkbox", "I acknowledge the privacy policy")
    with pytest.raises(guard.SubmitRefused):
        guard.check_answer("Do you consent to our AI policy?", "pill", "Yes")
    guard.check_answer("Do you consent to receive text messages?", "radio", "No")  # declining is fine
    with pytest.raises(guard.SubmitRefused):
        guard.check_answer("Signature (type your full name)", "text")
    guard.check_answer("How did you hear about us?", "radio", "LinkedIn")


def test_guard_nav_review_rules():
    nxt = {"url": "https://example.com/apply", "text": "Step 1 of 3", "step": [1, 3]}
    guard.check_nav("Next", nxt)
    with pytest.raises(guard.SubmitRefused):
        guard.check_nav("Submit", nxt)
    with pytest.raises(guard.SubmitRefused):  # a review page was seen earlier in this tab
        guard.check_nav("Continue", nxt, review_seen=True)
    with pytest.raises(guard.SubmitRefused):  # this page is the review step
        guard.check_nav("Continue", {"url": "https://example.com/a", "text": "Please review your application"})
    with pytest.raises(guard.SubmitRefused):  # last step
        guard.check_nav("Next", {"url": "https://example.com/a", "step": [3, 3]})
    with pytest.raises(guard.SubmitRefused):  # Indeed: Continue on the resume page can submit
        guard.check_nav("Continue", {"url": "https://smartapply.indeed.com/beta/indeedapply/form/resume", "text": "Add a resume"})


def test_report_marks_required_and_masks():
    from callback.fill import tabs
    rows = [{"kind": "text", "label": "First Name*", "required": True, "value": "Sam"},
            {"kind": "password", "label": "Password", "required": True, "value": "(filled, hidden)"},
            {"kind": "radio", "label": "Heard?*", "required": True, "value": "", "options": ["A", "B"]}]
    out = tabs.report(rows)
    assert "ok*" in out and "--*" in out and "[A / B]" in out and "1 required still empty" in out


# ---------------------------------------------------------------- browser

@needs_chrome
def test_new_tab_is_in_default_context(browser):
    from callback.fill import tabs
    before = {p["id"] for p in tabs.default_pages(browser)}
    tab = _open(browser, "greenhouse.html")
    after = {p["id"] for p in tabs.default_pages(browser)}
    assert tab.target_id in after and tab.target_id not in before and before <= after
    assert tabs.find_page(browser, tab.target_id[:12]).target_id == tab.target_id


@needs_chrome
def test_greenhouse_like_form(browser, tmp_path):
    from callback.fill import tabs
    tab = _open(browser, "greenhouse.html")
    rows = tabs.dump(tab)
    assert _row(rows, "First Name")["required"] and not _row(rows, "First Name")["value"]
    assert _row(rows, "legally authorized")["kind"] == "combobox"
    pdf = tmp_path / "Sam-Resume.pdf"
    pdf.write_bytes(b"%PDF-1.4\n" + b"0" * 300)
    essay = tmp_path / "why.txt"
    essay.write_text("Because the work fits.\nSecond line.")
    res = [tabs.act(tab, a, tmp_path, NOSLEEP) for a in [
        {"t": "text", "label": "^First Name", "value": "Sam"},
        {"t": "text", "label": "^Last Name", "value": "Rivera"},
        {"t": "text", "label": "^Email", "value": "sam@example.com"},
        {"t": "text", "label": "Why do you want", "file": "why.txt"},
        {"t": "combo", "label": "legally authorized", "match": "^Yes$"},
        {"t": "file", "label": "Resume", "path": str(pdf)},
        {"t": "text", "label": "Signature", "value": "Sam Rivera"},
        {"t": "check", "label": "privacy", "option": "acknowledge"},
    ]]
    assert all(r.startswith("ok") for r in res[:6]), res
    assert res[6].startswith("refused") and res[7].startswith("refused")
    rows = tabs.dump(tab)
    assert _row(rows, "First Name")["value"] == "Sam"
    assert "Second line" in _row(rows, "Why do you want")["value"]
    assert _row(rows, "legally authorized")["value"] == "Yes"
    assert _row(rows, "Resume/CV")["value"] == "Sam-Resume.pdf"
    left = {r["label"] for r in tabs.required_empty(rows)}
    assert any("Signature" in x for x in left) and any("privacy" in x for x in left)
    assert tab.eval("!!window.SUBMITTED") is False


@needs_chrome
def test_live_lessons_chip_hidden_input_typed_text(browser):
    """From the first live run: Greenhouse swaps the file input for a file-name chip; a hidden validation input
    shadows each dropdown; text typed into a dropdown's search box is not an answer."""
    from callback.fill import tabs
    tab = _open(browser, "greenhouse.html")
    rows = tabs.dump(tab)
    chip = _row(rows, "^Portfolio")
    assert chip["kind"] == "file" and chip["value"] == "Sam-Portfolio.pdf" and chip["required"]
    assert not any(r["kind"] == "text" and not r["label"] for r in rows)
    assert len([r for r in rows if "legally authorized" in (r["label"] or "")]) == 1
    tab.eval("document.getElementById('q1').value = 'Ye'")
    assert _row(tabs.dump(tab), "legally authorized")["value"] == ""


@needs_chrome
def test_background_tab_dropdown_opens(browser):
    """A tab opened in the background is 'hidden'; mouse input only reaches it with focus emulation (set on attach)."""
    from callback.fill import tabs
    tab = _open(browser, "greenhouse.html")
    tabs.open_tab(browser, "about:blank")  # another tab comes after ours
    assert tabs.act(tab, {"t": "combo", "label": "legally authorized", "match": "^Yes$"}, None, NOSLEEP).startswith("ok")
    tabs.act(tab, {"t": "combo", "label": "legally authorized", "match": "^No$"}, None, NOSLEEP)
    assert _row(tabs.dump(tab), "legally authorized")["value"] == "No"


@needs_chrome
def test_combo_search_and_nomatch(browser):
    from callback.fill import tabs
    tab = _open(browser, "greenhouse.html")
    assert tabs.act(tab, {"t": "combo", "label": "legally authorized", "match": "^No$", "search": "No"}, None, NOSLEEP).startswith("ok")
    r = tabs.act(tab, {"t": "combo", "label": "legally authorized", "match": "Maybe"}, None, NOSLEEP)
    assert r.startswith("NOMATCH") and "Yes" in r


@needs_chrome
def test_ashby_pills_radios_checkboxes_password(browser):
    from callback.fill import tabs
    tab = _open(browser, "ashby.html")
    assert tabs.act(tab, {"t": "pill", "label": "sponsorship", "choice": "No"}, None, NOSLEEP).startswith("ok")
    assert tabs.act(tab, {"t": "pill", "label": "AI policy", "choice": "Yes"}, None, NOSLEEP).startswith("refused")
    assert tabs.act(tab, {"t": "radio", "label": "hear about", "option": "Company website"}, None, NOSLEEP).startswith("ok")
    assert tabs.act(tab, {"t": "check", "label": "tools", "option": "HubSpot"}, None, NOSLEEP).startswith("ok")
    tab.eval("document.getElementById('pw').value = 'Sekr1t-Value-9'")
    rows = tabs.dump(tab)
    assert _row(rows, "sponsorship")["value"] == "No"
    assert _row(rows, "hear about")["value"] == "Company website"
    assert _row(rows, "tools")["value"] == "HubSpot"
    pw = _row(rows, "password")
    assert pw["value"] == "(filled, hidden)"
    assert "Sekr1t" not in tabs.report(rows) and "Sekr1t" not in str(rows)


@needs_chrome
def test_secret_typed_not_returned(browser):
    from callback.fill import tabs
    tab = _open(browser, "ashby.html")
    n = tabs.secret(tab, "Typed-Pw-42!")
    assert n == 1 and tab.eval("document.getElementById('pw').value") == "Typed-Pw-42!"
    assert "Typed-Pw" not in tabs.report(tabs.dump(tab))


@needs_chrome
def test_workday_listbox_and_review_memory(browser, tmp_path):
    from callback.fill import tabs
    tab = _open(browser, "workday.html")
    assert _row(tabs.dump(tab), "Country")["kind"] == "listbox"
    assert tabs.act(tab, {"t": "combo", "label": "^Country", "match": "^Canada$"}, None, NOSLEEP).startswith("ok")
    assert _row(tabs.dump(tab), "Country")["value"] == "Canada"
    mem = tabs.ReviewMemory(tmp_path / "review-seen.json")
    assert tabs.nav(tab, "^Next$", mem, NOSLEEP).startswith("ok")
    assert mem.seen(tab.target_id)  # Step 3 of 3 + "Review your application"
    tab.eval("document.querySelector('#s2 button').click()")  # the person goes Back to an earlier page
    r = tabs.nav(tab, "^Next$", mem, NOSLEEP)
    assert r.startswith("refused") and "review page was already shown" in r


@needs_chrome
def test_indeed_resume_check(browser):
    from callback.fill import tabs
    tab = _open(browser, "indeed.html")
    r = tabs.indeed_resume_check(tab, "/packs/7/Sam-Resume-Ops.pdf")
    assert not r["ok"] and "Old-Resume-Another-Role.pdf" in r["say"]
    assert tabs.indeed_resume_check(tab, "Old-Resume-Another-Role.pdf")["ok"]


@needs_chrome
def test_cross_site_iframe(browser, server, tmp_path):
    from callback.fill import tabs
    tab = tabs.open_tab(browser, server + "/outer.html")
    import time
    time.sleep(1)
    rows = tabs.dump(tab)
    assert any(r["label"].startswith("First name") for r in rows), rows
    pdf = tmp_path / "cv.pdf"
    pdf.write_bytes(b"%PDF-1.4\n" + b"0" * 300)
    assert tabs.act(tab, {"t": "text", "label": "First name", "value": "Sam"}, None, NOSLEEP).startswith("ok")
    assert tabs.act(tab, {"t": "file", "label": "resume", "path": str(pdf)}, None, NOSLEEP).startswith("ok")
    assert tabs.act(tab, {"t": "select", "label": "Source", "match": "Job board"}, None, NOSLEEP).startswith("ok")
    rows = tabs.dump(tab)
    assert _row(rows, "First name")["value"] == "Sam" and _row(rows, "Upload resume")["value"] == "cv.pdf"
    assert _row(rows, "Source")["value"] == "Job board"
