from datetime import date
from email.message import EmailMessage

import pytest

from callback import dashboard, inbox, notify, outreach, paths, schedule, tools
from callback.tracker import CsvTracker


def eml(subject, body, frm="no-reply@example.com", name="Northwind Outdoor"):
    m = EmailMessage()
    m["Subject"], m["From"], m["Date"] = subject, f"{name} <{frm}>", "Tue, 15 Dec 2026 10:00:00 +0000"
    m.set_content(body)
    return inbox.parse_message(bytes(m))


def test_classify():
    assert inbox.classify(eml("Thank you for applying to Northwind", "We received your application.")) == "confirmation"
    assert inbox.classify(eml("Your application", "Unfortunately we decided to move forward with other candidates.")) == "rejection"
    assert inbox.classify(eml("Next steps", "We'd like to schedule a phone screen this week.")) == "interview"
    m = eml("Your verification code", "Your verification code is 482913.")
    assert inbox.classify(m) == "otp" and inbox.otp_code(m) == "482913"


def test_sync_confirms_with_proof(me, job):
    t = CsvTracker(me / "tracker.csv")
    rid = t.add([job])[0]["id"]
    res = inbox.sync([eml("Thank you for applying to Northwind Outdoor", "Marketing Operations Manager application received")], t)
    assert res[0]["id"] == rid
    row = t.get(rid)
    assert row["status"] == "confirmed" and row["verified"] == "yes" and "Thank you" in row["evidence_ref"]


def test_no_match_no_change(me, job):
    t = CsvTracker(me / "tracker.csv")
    rid = t.add([job])[0]["id"]
    inbox.sync([eml("Thank you for applying to Other Corp", "Welder role", name="Other Corp", frm="jobs@example.org")], t)
    assert t.get(rid)["status"] == "found"


def test_digest_and_followups():
    rows = [{"id": "1", "company": "A", "title": "T", "status": "submitted", "submitted_at": "2026-12-01"}]
    assert notify.due_follow_ups(rows, date(2026, 12, 16))
    d = notify.digest(rows, [], [], date(2026, 12, 16))
    assert "Follow-ups due" in d and "A, T" in d


def test_schedule_files(me):
    assert "<key>Label</key><string>com.callback.daily</string>" in schedule.launchd_plist(7, 5)
    assert schedule.cron_line(7, 5).startswith("5 7-23 * * *")
    assert "/XML" in schedule.schtasks_args(7, 5)
    schedule.stop("test")
    assert paths.is_killed()
    schedule.start()
    assert not paths.is_killed()


def test_outreach_rules(me):
    from datetime import datetime, timezone
    clock = lambda: datetime(2026, 12, 15, 10, 0, tzinfo=timezone.utc)  # a Tuesday, in sending hours
    it = outreach.add_draft("hm@example.com", "Hello", "Body")
    assert outreach.run(dry_run=False, sender=lambda i: None)[0].startswith("Nothing approved")
    outreach.approve([it["id"]])
    sent = []
    assert "Sent" in outreach.run({"outreach": {"daily_caps": {"email": 1}}}, dry_run=False, sender=sent.append, clock=clock)[0]
    it2 = outreach.add_draft("b@example.com", "Hi", "B")
    outreach.approve([it2["id"]])
    assert "Waiting" in outreach.run({"outreach": {"daily_caps": {"email": 5}}}, dry_run=False, sender=sent.append, clock=clock)[0]
    assert len(sent) == 1
    schedule.stop()
    assert "kill switch" in outreach.run(dry_run=False, sender=sent.append)[0]
    li = outreach.add_draft("x", "s", "b", channel="linkedin")
    schedule.start()


def test_dashboard_and_tools(prof, job):
    rows = [{"id": "1", "company": "A", "title": "T", "status": "needs_you", "needs_you": "essay"}]
    html = dashboard.render(rows, [{"company": "B", "title": "U", "fit_score": 8}], "Jordan")
    assert "Needs you" in html and "essay" in html and "<script" not in html
    assert "Your proof" in tools.interview_sheet(prof, job)
    t, r = tools.offer_compare([{"name": "A", "base": 70000}, {"name": "B", "base": 40, "unit": "hour"}])
    assert r[0]["name"] == "B"
    assert "This week" in tools.pace([], prof.answers, date(2026, 12, 16))
    assert "Nothing to measure" in tools.measure([], today=date(2026, 12, 16))
