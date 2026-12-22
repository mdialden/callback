"""The tab filler against local pages in a headless Chrome (file:// only, no network). Skipped without Chrome."""
import json
from pathlib import Path

import pytest

from conftest import free_port
from callback import build

FIX = Path(__file__).parent / "fixtures" / "fill"
pytestmark = pytest.mark.skipif(not build.find_chrome(), reason="needs Chrome")
PORT = free_port()


class FakeStore:
    backend = "testvault"

    def __init__(self):
        self.saved = {}

    def has(self, name):
        return name in self.saved

    def get(self, name):
        return self.saved[name]

    def create(self, name, username="", url=""):
        self.saved[name] = "Pw-test-Xy7!9"
        return self.saved[name]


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


def _state(b, target_id, expr):
    from callback.fill.cdp import Tab
    tab = Tab(b, target_id, b.call("Target.attachToTarget", {"targetId": target_id, "flatten": True})["sessionId"])
    return json.loads(tab.eval(f"JSON.stringify({expr})"))


def _item(name, **kw):
    return {"id": name, "company": "Example Co", "title": "Role", "url": (FIX / name).resolve().as_uri(), "country": "US", **kw}


def test_widgets_combobox_pills_unlabeled_files(browser, prof, tmp_path):
    from callback.fill.engine import fill_one
    from callback.fill.progress import Progress
    r_pdf, c_pdf = tmp_path / "resume.pdf", tmp_path / "cover.pdf"
    for p in (r_pdf, c_pdf):
        p.write_bytes(b"%PDF-1.4\n" + b"0" * 500)
    prog = Progress(tmp_path / "_fill")
    r = fill_one(browser, _item("widgets.html", files={"resume": str(r_pdf), "cover": str(c_pdf)}), prof.answers, progress=prog)
    assert r["verdict"] == "Just Submit", r
    st = _state(browser, r["tab"], "{src: window.__src, pill: window.__pill, sub: !!window.__submitted, "
                                   "f1: document.getElementById('f1').files[0].name, f2: document.getElementById('f2').files[0].name}")
    assert st == {"src": "Company website", "pill": "No", "sub": False, "f1": "resume.pdf", "f2": "cover.pdf"}
    assert prog.latest()["widgets.html"]["verdict"] == "Just Submit"
    assert "Jordan" not in prog.jsonl.read_text()  # answer values are not logged


def test_guard_refuses_submit_and_enter(browser):
    from callback.fill.engine import read
    from callback.fill.guard import SubmitRefused
    tab = browser.new_tab("about:blank")
    tab.goto(_item("widgets.html")["url"])
    from callback.fill import forms
    tab.eval(forms.GUARD_JS)
    read(tab)
    with pytest.raises(SubmitRefused):
        tab.click("#go")
    tab.eval("document.getElementById('fn').focus()")
    with pytest.raises(SubmitRefused):
        tab.press("Enter")
    with pytest.raises(Exception):
        tab.eval("document.getElementById('app').requestSubmit()")
    assert tab.eval("!!window.__submitted") is False
    tab.close()


@pytest.mark.parametrize("page,verdict,word", [("captcha.html", "Blocked", "bot check"),
                                               ("consent.html", "Blocked", "consent gate"),
                                               ("closed.html", "Blocked", "closed")])
def test_stops_at_blockers(browser, prof, page, verdict, word):
    from callback.fill.engine import fill_one
    r = fill_one(browser, _item(page), prof.answers)
    assert r["verdict"] == verdict and word in r["reasons"][0]
    if page == "consent.html":
        assert _state(browser, r["tab"], "!!window.__consented") is False


def test_multistep_stops_at_review(browser, prof):
    from callback.fill.engine import fill_one
    r = fill_one(browser, _item("multistep.html", ats="workday"), prof.answers)
    assert r["verdict"] == "Just Submit" and r["steps"] == 3, (r["reasons"], r["steps"])
    st = _state(browser, r["tab"], "{heard: window.__heard, sub: !!window.__submitted, fn: document.getElementById('fn').value}")
    assert st == {"heard": "Company website", "sub": False, "fn": "Jordan"}


def test_account_signup_with_consent(browser, prof):
    from callback.fill.engine import fill_one
    answers = {**prof.answers, "accounts": {"consent": "per_family", "families": ["workday"]}}
    store = FakeStore()
    r = fill_one(browser, _item("signup.html", ats="workday"), answers, store=store)
    assert r["verdict"] == "Needs you" and r["account_secret_name"] == "callback-workday-example-co"
    assert "Pw-test" not in json.dumps(r)
    st = _state(browser, r["tab"], "{p1: document.getElementById('p1').value === document.getElementById('p2').value && "
                                   "document.getElementById('p1').value.length > 5, terms: document.getElementById('terms').checked, "
                                   "sub: !!window.__submitted, e: document.getElementById('e').value}")
    assert st == {"p1": True, "terms": False, "sub": False, "e": prof.answers["identity"]["email"]}


def test_account_without_consent_needs_you(browser, prof):
    from callback.fill.engine import fill_one
    r = fill_one(browser, _item("signup.html", ats="workday"), prof.answers, store=FakeStore())
    assert r["verdict"] == "Needs you" and "say yes" in r["reasons"][0]
    assert _state(browser, r["tab"], "document.getElementById('p1').value") == ""


def test_same_origin_iframe(browser, prof):
    from callback.fill.engine import fill_one
    r = fill_one(browser, _item("framed.html"), prof.answers)
    assert r["verdict"] == "Just Submit" and r["filled"] == 2, r
    st = _state(browser, r["tab"], "document.getElementById('gh').contentDocument.getElementById('fn').value")
    assert st == "Jordan"


def test_refill_reopens_lost_tab(browser, prof, tmp_path, monkeypatch):
    from callback import fill
    from callback.fill.progress import Progress
    prog = Progress(tmp_path / "_fill")
    first = fill.fill_one(browser, _item("framed.html"), prof.answers, progress=prog)
    browser.call("Target.closeTarget", {"targetId": first["tab"]})
    import time
    time.sleep(0.5)
    out = fill.refill(prof.answers, {"framed.html": _item("framed.html")}, port=PORT, progress=prog)
    assert len(out) == 1 and out[0]["tab"] != first["tab"] and out[0]["verdict"] == "Just Submit"


@pytest.mark.skipif(not __import__("shutil").which("node"), reason="needs Node 22+")
def test_node_transport(browser):
    from callback.fill.cdp import Browser
    b = Browser(PORT, transport="node")
    try:
        tab = b.new_tab("about:blank")
        assert tab.eval("1 + 1") == 2
        tab.close()
    finally:
        b.close()
