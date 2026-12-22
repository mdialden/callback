import json
import shutil
from pathlib import Path

import pytest

from conftest import free_port
from callback import build
from callback.fill import forms

FIX = Path(__file__).parent / "fixtures"


def test_refuse_final():
    for t in ("Submit", "Submit application", "Apply now", "Send", "I accept"):
        with pytest.raises(forms.SubmitRefused):
            forms.refuse_if_final(t)
    forms.refuse_if_final("Next")
    forms.refuse_if_final("Upload resume")


def test_plan_fill(prof):
    fields = [
        {"uid": "a", "kind": "text", "label": "First name", "required": True, "value": ""},
        {"uid": "b", "kind": "file", "label": "Resume/CV", "required": True, "value": ""},
        {"uid": "c", "kind": "checkbox", "label": "I agree to the privacy policy", "required": True, "value": ""},
        {"uid": "d", "kind": "textarea", "label": "Why do you want to work here?", "required": True, "value": ""},
        {"uid": "e", "kind": "select", "label": "Will you require visa sponsorship?", "required": True, "value": "",
         "options": ["", "Yes", "No"]},
    ]
    plan = {p["uid"]: p for p in forms.plan_fill(fields, prof.answers, {"country": "US"}, {"resume": "/x/r.pdf"})}
    assert plan["a"]["action"] == "fill"
    assert plan["b"]["action"] == "file"
    assert plan["c"]["action"] == "never"
    assert plan["d"]["action"] == "leave"
    assert plan["e"]["value"] == "No"
    verdict, reasons = forms.outcome(list(plan.values()), None)
    assert verdict == "Needs you" and len(reasons) == 2


def test_captcha_blocked():
    assert "bot check" in forms.detect_blockers({"frames": ["https://www.google.com/recaptcha/api2/anchor"], "text": ""})
    assert forms.outcome([], "bot check on the page")[0] == "Blocked"


def test_greenhouse_direct():
    assert forms.greenhouse_direct("https://boards.greenhouse.io/acme?gh_jid=123") == \
        "https://boards.greenhouse.io/embed/job_app?for=acme&token=123"


@pytest.mark.skipif(not build.find_chrome(), reason="needs Chrome")
def test_fill_real_form_never_submits(prof, tmp_path):
    from callback import fill
    from callback.fill.cdp import Browser
    pdf = tmp_path / "r.pdf"
    pdf.write_bytes(b"%PDF-1.4\n" + b"0" * 2000)
    port = free_port()
    proc = fill.launch(port, tmp_path / "profile", headless=True)
    b = None
    try:
        b = Browser(port)
        item = {"id": "1", "company": "Test", "title": "T", "url": (FIX / "form.html").resolve().as_uri(), "country": "US",
                "files": {"resume": str(pdf)}}
        r = fill.fill_one(b, item, prof.answers, tmp_path / "log.jsonl")
        assert r["verdict"] == "Needs you" and r["filled"] >= 6
        tabs = json.load(__import__("urllib.request").request.urlopen(f"http://127.0.0.1:{port}/json"))
        t = [x for x in tabs if x["type"] == "page" and "form.html" in x["url"]][0]
        from callback.fill.cdp import Tab
        tab = Tab(b, t["id"], b.call("Target.attachToTarget", {"targetId": t["id"], "flatten": True})["sessionId"])
        st = json.loads(tab.eval("JSON.stringify({p: document.querySelector('[name=privacy]').checked, n: document.querySelector('[name=news]').checked, s: !!window.__submitted, sp: (document.querySelector('input[name=spons]:checked')||{}).value})"))
        assert st == {"p": False, "n": False, "s": False, "sp": "n"}
        assert tab.eval("window.__callbackHandedOver") is True  # the person's own Submit works from here on
        tab.eval("window.__callbackHandedOver = false")  # as while Callback works on the page
        with pytest.raises(Exception, match="guard|script failed"):
            tab.eval("document.getElementById('app').submit()")
        assert (tmp_path / "log.jsonl").read_text().strip()
    finally:
        if b:
            b.close()
        if proc:
            proc.terminate()
