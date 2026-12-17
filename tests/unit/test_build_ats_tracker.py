import shutil

import pytest

from callback import ats, build
from callback.tracker import CsvTracker, SqliteTracker

CHROME = build.find_chrome()


def test_resume_html_scores_100(prof, job, tmp_path):
    plan = build.plan_resume(prof, job["description"])
    html = build.resume_html(prof, plan)
    s = ats.check_structure(html, template=False)
    assert s["score"] == 100, s
    assert "[" not in ats.visible_text(html)


def test_tailor_no_pdf(prof, job, tmp_path):
    r = build.tailor(prof, job, tmp_path / "p", make_pdf=False)
    assert r["claims_errors"] == 0
    for f in ("resume.html", "cover.md", "claims.md", "ats.txt", "pack.json"):
        assert (tmp_path / "p" / f).is_file()


@pytest.mark.skipif(not CHROME or not shutil.which("pdftotext"), reason="needs Chrome and pdftotext")
def test_tailor_pdf_gate(prof, job, tmp_path):
    r = build.tailor(prof, job, tmp_path / "p")
    assert r["pdf"] and r["ats_pass"] and r["ready"], r


def test_expired_cert_left_off(prof):
    assert build.expired({"expires": "01/2020"})
    assert not build.expired({"expires": "01/2099"})


@pytest.mark.parametrize("kind", [CsvTracker, SqliteTracker])
def test_tracker(kind, tmp_path, job):
    t = kind(tmp_path / ("t.csv" if kind is CsvTracker else "t.sqlite"))
    added = t.add([job, job])
    assert len(added) == 1
    rid = added[0]["id"]
    with pytest.raises(ValueError):
        t.update(rid, status="confirmed")  # no proof
    t.update(rid, status="confirmed", evidence_ref="email: Application received")
    assert t.get(rid)["verified"] == "yes"
    with pytest.raises(ValueError):
        t.update(rid, status="nonsense")
    assert t.events()


def test_estimates_and_gaps_never_written(prof, job):
    j = prof.record.jobs[0]
    j.results.append("Cut costs about 40% (no source; estimate; NOT used in writing)")
    j.results.append("Numbers: needs_you (skipped for now)")
    plan = build.plan_resume(prof, job["description"] + " costs", max_bullets=20)
    text = " ".join(b for x in plan["jobs"] for b in x["bullets"])
    assert "40%" not in text and "needs_you" not in text
