from callback import answers as A
from callback import claims


def test_traps(prof):
    ans = dict(prof.answers)
    for label, key, _ in A.TRAPS:
        k, _ = A.classify(label)
        assert k == key, label


def test_consent_never_ticked(prof):
    r = A.answer("I agree to the privacy policy and terms", prof.answers, {}, "checkbox")
    assert r["status"] == "never_tick"
    r = A.answer("Send me marketing emails about new jobs", prof.answers, {}, "checkbox")
    assert r["status"] in ("answered", "never_tick") and r.get("value") in (None, "No", False)


def test_essay_needs_you(prof):
    assert A.answer("Why do you want to work here?", prof.answers, {}, "textarea")["status"] == "needs_you"


def test_claims_catch_invented(prof, job):
    text = "Ran Marketo for 12 years and grew revenue 300%. [Company] loved it."
    f = claims.check(text, prof.record, prof.facts, posting=job["description"], target_company=job["company"])
    rules = {x.rule for x in f if x.severity == "error"}
    assert {"number", "placeholder", "posting_only"} <= rules


def test_claims_pass_record_line(prof, job):
    line = prof.record.jobs[0].results[0]
    rows = claims.claims_table([line], prof.record)
    assert rows[0]["verdict"] == "ok"
