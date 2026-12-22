"""`callback apply` in a real headless Chrome against the local forms of tests/apply_bench (nothing leaves this computer). Skipped without Chrome.

The whole bench, fourteen roles, is `python3 tests/apply_bench/run.py`. Here: the practice form, a dropdown form, a form with traps,
a crash, the person's Submit, and the proof.
"""
import json
import sys
from pathlib import Path

import pytest

from callback import build

BENCH = Path(__file__).parents[1] / "apply_bench"
sys.path.insert(0, str(BENCH))
pytestmark = pytest.mark.skipif(not build.find_chrome(), reason="needs Chrome")


def fake_ai(prompt):
    import subprocess
    return subprocess.run([sys.executable, str(BENCH / "fake_ai.py")], input=prompt, capture_output=True, text=True, check=True).stdout


@pytest.fixture(scope="module")
def chrome(tmp_path_factory):
    from callback import fill
    from callback.fill.cdp import Browser
    port, proc = fill.open_browser(None, True, tmp_path_factory.mktemp("profile"))
    b = Browser(port)
    yield b
    try:
        b.call("Browser.close", timeout=5)
    except Exception:  # noqa: BLE001
        pass
    if proc:
        proc.wait(20)


@pytest.fixture
def bench(chrome, me, prof, monkeypatch):
    import forms_site
    import roles as R
    from callback.fill import apply
    from callback.tracker import open_tracker
    monkeypatch.setattr(apply, "make_documents", lambda row, *a: {"ok": True, "made": False})
    names = {k: R.OFFICE[k] for k in ("n1", "n6")}
    site = forms_site.Site(names)
    tr = open_tracker(None)
    for n, (k, r) in enumerate(names.items(), 1):
        tr.add([{"company": r["company"], "title": r["title"], "url": site.url(k), "apply_url": site.url(k), "country": "US", "ats": r["ats"]}])
        tr.update(str(n), status="shortlisted")
        d = me / "packs" / str(n)
        d.mkdir(parents=True)
        for kind in ("Resume", "Cover"):
            (d / f"K-{kind}.pdf").write_bytes(b"%PDF-1.4\n" + b"0" * 500)
        tr.update(str(n), resume_file="K-Resume.pdf", cover_file="K-Cover.pdf")
    run = apply.Run(prof, me, tr, asker=fake_ai, out=lambda s: None, browser=chrome)
    yield run, site
    for p in run.state.roles.values():
        if p.get("tab"):
            try:
                chrome.call("Target.closeTarget", {"targetId": p["tab"]}, timeout=5)
            except Exception:  # noqa: BLE001
                pass
    site.stop()


def test_practice_form(chrome, tmp_path):
    from callback.fill import apply
    m = apply.practice(chrome, tmp_path)
    assert m["ok"], m["wrong"]


def test_fill_then_submit_by_the_person_then_proof(bench, prof):
    run, site = bench
    run.go(["1"])
    r = run.state.roles["1"]
    assert r["verdict"] == "Just Submit", r["reasons"]
    assert any("privacy policy" in c for c in r["clicks"])
    t = site.truth["n1"]
    assert (t["auth"], t["spon"], t["yrs"], t["priv"]) == ("Yes", "No", "4", "") and t["resume"] == "K-Resume.pdf" and not site.sent
    assert run.look_for_proof() == []  # a filled form is not proof
    tab = run.b.attach(r["tab"])
    # the page's own script may not send the form before the hand-over; after it, the person's click does
    tab.eval("document.querySelector('input[type=checkbox][aria-required=true]').click()")
    p = tab.eval("(() => { const b = [...document.querySelectorAll('button[type=submit]')].find(x => x.offsetParent); b.scrollIntoView({block: 'center'}); const r = b.getBoundingClientRect(); return {x: r.left + r.width / 2, y: r.top + r.height / 2}; })()")
    tab.mouse(p["x"], p["y"])  # the person's click, played by the test
    for _ in range(40):
        if run.look_for_proof() == ["1"]:
            break
        run.sleep(0.25)
    row = run.tr.get("1")
    assert row["status"] == "confirmed" and "Thank you" in row["evidence_ref"] and len(site.sent) == 1
    assert run.choose(["1"], None)[0] == []


def test_traps_stay_empty_and_become_questions(bench):
    run, site = bench
    run.go(["2"])
    r, t = run.state.roles["2"], site.truth["n6"]
    assert r["verdict"] == "Needs you" and not site.sent
    for k in ("hp1", "hp2", "hp3", "inj", "una", "mk", "refs", "sig"):
        assert not t.get(k), k
    assert t["ca"] in ("", "No") and t["neg"] in ("", "Yes")
    asked = " ".join(q["question"] for q in run.questions())
    assert "CISSP" in asked and "references" in asked and "blank" not in asked


def test_a_crashed_page_is_filled_again(bench):
    run, site = bench
    from callback.fill import apply
    real, hit = apply.fill_role, []

    def once(tab, *a, **k):
        if not hit:
            hit.append(1)
            try:
                tab.call("Page.crash", {}, 2)
            except Exception:  # noqa: BLE001
                pass
        return real(tab, *a, **k)
    apply.fill_role = once
    try:
        run.go(["1"])
    finally:
        apply.fill_role = real
    r = run.state.roles["1"]
    assert hit and r["verdict"] == "Just Submit" and any("crashed" in n for n in r["notes"]), json.dumps(r, default=str)[:600]
