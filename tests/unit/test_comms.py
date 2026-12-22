"""Offline tests for inbox, notify, schedule and outreach. No network, no real scheduler, no real mail."""
import io
import json
import urllib.error
from datetime import date, datetime, timedelta, timezone
from email.message import EmailMessage

import pytest

from callback import inbox, notify, outreach, paths, schedule
from callback.tracker import CsvTracker


def eml(subject, body, frm="no-reply@example.com", name="Northwind Outdoor", date_hdr="Tue, 15 Dec 2026 10:00:00 +0000",
        mid=None, html=False, headers=None):
    m = EmailMessage()
    m["Subject"], m["From"], m["Date"] = subject, f"{name} <{frm}>", date_hdr
    if mid:
        m["Message-ID"] = mid
    for k, v in (headers or {}).items():
        m[k] = v
    if html:
        m.set_content("")
        m.add_alternative(f"<html><body><p>{body}</p></body></html>", subtype="html")
        m.get_payload().pop(0)
    else:
        m.set_content(body)
    return inbox.parse_message(bytes(m))


def rows_of(*specs):
    out = []
    for i, (company, title, status) in enumerate(specs, 1):
        out.append({"id": str(i), "company": company, "title": title, "status": status, "url": "", "submitted_at": "2026-12-01"})
    return out


# ---------------------------------------------------------------- inbox: sorting

@pytest.mark.parametrize("subject,body,kind", [
    ("Application received", "Thank you for applying for the Warehouse Associate role. If your experience matches, "
                             "we will contact you to schedule an interview.", "confirmation"),
    ("Interview invitation", "We would like to invite you to an interview for the Line Cook position.", "interview"),
    ("Next steps", "Please book a time on my calendly for a phone screen.", "interview"),
    ("Your application", "We regret to inform you that the position has been filled.", "rejection"),
    ("Update", "Unfortunately we have decided to move forward with other candidates.", "rejection"),
    ("Documents", "Could you send a copy of your licence and two references?", "request"),
    ("Automatic reply: Application", "I am currently out of the office until Monday.", "auto_reply"),
    ("Your security code", "Your security code is 773120. It expires in 10 minutes.", "otp"),
    ("Offer of employment", "We are pleased to offer you the position of Care Aide.", "offer"),
    ("Assessment", "Please complete the skills test within 3 days.", "assessment"),
    ("Opportunity", "I'm a recruiter with a staffing agency and came across your profile.", "recruiter"),
    ("Newsletter", "Our spring sale starts now.", "other"),
])
def test_classify_detail(subject, body, kind):
    assert inbox.classify_detail(eml(subject, body))["kind"] == kind


def test_classify_legacy_folds_new_kinds():
    assert inbox.classify(eml("Out of office", "Automatic reply: I am away")) == "other"
    assert inbox.classify(eml("Docs", "Could you send your transcripts?")) == "other"
    assert inbox.classify(eml("Interview", "We'd like to schedule a call to interview you")) == "interview"


def test_conditional_interview_line_is_not_an_interview():
    m = eml("Thanks for your application", "We have received your application. Should your profile be a fit, "
            "we will reach out to schedule a phone screen.")
    assert inbox.classify_detail(m)["kind"] == "confirmation"


def test_html_only_body_and_otp_code():
    m = eml("Verify your email", "Your verification code is <b>482913</b>", html=True)
    assert "482913" in m["body"] and inbox.otp_code(m) == "482913"


def test_recent_codes_window():
    now = datetime(2026, 12, 15, 10, 5, tzinfo=timezone.utc)
    fresh = eml("Your login code", "Your login code is 123456", name="ADP", frm="noreply@example.org")
    old = eml("Your login code", "Your login code is 999999", date_hdr="Tue, 15 Dec 2026 08:00:00 +0000")
    got = inbox.recent_codes([fresh, old], within_minutes=15, now=now)
    assert [g["code"] for g in got] == ["123456"]
    assert inbox.recent_codes([fresh], sender_hint="workday", now=now) == []


def test_sort_replies_order_and_actions():
    msgs = [eml("Rejected", "We regret to inform you"), eml("Offer", "pleased to offer you the role"),
            eml("Interview", "an interview next week")]
    kinds = [m["kind"] for m in inbox.sort_replies(msgs)]
    assert kinds == ["offer", "interview", "rejection"]
    assert all(m["action"] for m in inbox.sort_replies(msgs))


# ---------------------------------------------------------------- inbox: matching

def test_match_by_sender_domain():
    rows = rows_of(("Example Health", "Laboratory Assistant", "submitted"), ("Acme Logistics", "Forklift Driver", "submitted"))
    m = inbox.match_detail(eml("Your application", "Thank you", frm="careers@example.com", name="Careers"), rows)
    assert m["row"]["id"] == "1" and m["why"] == "domain"


def test_match_ats_sender_with_employer_name(monkeypatch):
    monkeypatch.setattr(inbox, "ATS_SENDER_DOMAINS", inbox.ATS_SENDER_DOMAINS + ("example.org",))
    rows = rows_of(("Acme Logistics", "Forklift Driver", "submitted"))
    m = inbox.match_detail(eml("Thanks for applying", "We received your application for Forklift Driver.",
                               frm="no-reply@example.org", name="Acme Logistics"), rows)
    assert m and m["why"] == "ats_name" and "title word" in m["evidence"]


def test_common_word_employer_needs_domain(monkeypatch):
    monkeypatch.setattr(inbox, "COMMON_WORD_COMPANIES", inbox.COMMON_WORD_COMPANIES | {"example"})
    monkeypatch.setattr(inbox, "ATS_SENDER_DOMAINS", inbox.ATS_SENDER_DOMAINS + ("example.org",))  # a job board sender
    rows = rows_of(("Example", "Cashier", "submitted"))
    assert inbox.match(eml("Example job search tips", "New job alerts for your application", frm="alerts@example.org",
                           name="Job Alerts"), rows) is None
    assert inbox.match(eml("Application received", "Thanks", frm="hr@example.com", name="HR"), rows)["id"] == "1"


def test_ambiguous_same_employer_two_roles_left_alone():
    rows = rows_of(("Acme Logistics", "Forklift Driver", "submitted"), ("Acme Logistics", "Shipping Clerk", "submitted"))
    assert inbox.match(eml("Acme Logistics application", "Thank you for applying"), rows) is None
    assert inbox.match(eml("Acme Logistics application: Shipping Clerk", "Thank you for applying"), rows)["id"] == "2"


def test_ats_sender_alone_does_not_match(monkeypatch):
    monkeypatch.setattr(inbox, "ATS_SENDER_DOMAINS", inbox.ATS_SENDER_DOMAINS + ("example.org",))
    rows = rows_of(("Northwind Outdoor", "Sales Associate", "submitted"))
    assert inbox.match(eml("Your account", "Welcome", frm="no-reply@example.org", name="Workday"), rows) is None


# ---------------------------------------------------------------- inbox: sync

def _tracker(me, *jobs):
    t = CsvTracker(me / "tracker.csv")
    ids = [r["id"] for r in t.add([{"company": c, "title": ti, "url": "https://jobs.example.net/1"} for c, ti in jobs])]
    return t, ids


def test_sync_confirmation_sets_proof_and_follow_up(me):
    t, (rid,) = _tracker(me, ("Northwind Outdoor", "Sales Associate"))
    res = inbox.sync([eml("Thank you for applying to Northwind Outdoor", "Sales Associate application received", mid="<a1@x>")],
                     t, follow_days=7)
    row = t.get(rid)
    assert row["status"] == "confirmed" and row["verified"] == "yes" and row["evidence_kind"] == "email"
    assert "<a1@x>" in row["evidence_ref"] and row["follow_up_at"] == "2026-12-24"  # 7 business days after Tue 15 Dec
    assert res[0]["changed"]["status"] == "confirmed" and res[0]["match"]


def test_sync_is_idempotent_and_status_moves_forward_only(me):
    t, (rid,) = _tracker(me, ("Northwind Outdoor", "Sales Associate"))
    t.update(rid, status="interview", evidence_ref="page", evidence_kind="page")
    conf = eml("Thank you for applying to Northwind Outdoor", "application received", mid="<c@x>")
    inbox.sync([conf], t)
    assert t.get(rid)["status"] == "interview"
    rej = eml("Northwind Outdoor: your application", "We regret to inform you we will not be moving forward.", mid="<r@x>")
    inbox.sync([rej], t)
    assert t.get(rid)["status"] == "rejected"
    t.update(rid, status="interview")
    res = inbox.sync([rej], t)  # same message again: no change
    assert t.get(rid)["status"] == "interview" and res[0]["changed"] == {}


def test_sync_request_sets_needs_you(me):
    t, (rid,) = _tracker(me, ("Northwind Outdoor", "Sales Associate"))
    t.update(rid, status="submitted")
    inbox.sync([eml("Northwind Outdoor application", "Could you send two references for the position?")], t)
    row = t.get(rid)
    assert row["reply_kind"] == "request" and "asked for" in row["needs_you"] and row["status"] == "submitted"


def test_sync_interview_reply_counts_as_proof(me):
    t, (rid,) = _tracker(me, ("Northwind Outdoor", "Sales Associate"))
    inbox.sync([eml("Interview with Northwind Outdoor", "We would like to interview you for the Sales Associate role.")], t)
    row = t.get(rid)
    assert row["status"] == "interview" and row["evidence_kind"] == "email" and row["follow_up_at"] == "2026-12-16"


def test_sync_skips_unrelated_mail(me):
    t, _ = _tracker(me, ("Northwind Outdoor", "Sales Associate"))
    assert inbox.sync([eml("Weekly news", "Hello", frm="news@example.org", name="Shop")], t) == []


def test_follow_up_business_days():
    assert inbox.follow_up_date("2026-12-18", 1) == "2026-12-21"  # Friday -> Monday
    assert inbox.follow_up_date("2026-12-18", 7, business=False) == "2026-12-25"


# ---------------------------------------------------------------- inbox: fetchers (fakes only)

class FakeIMAP:
    def __init__(self, raw):
        self.raw, self.calls = raw, []

    def login(self, u, p):
        self.calls.append("login")

    def select(self, folder, readonly=False):
        self.calls.append(("select", readonly))
        return "OK", [b"1"]

    def search(self, charset, *crit):
        return "OK", [b"1"]

    def fetch(self, i, what):
        self.calls.append(("fetch", what))
        return "OK", [(b"1 (BODY[] {10}", self.raw), b")"]

    def logout(self):
        self.calls.append("logout")


def test_imap_read_only(monkeypatch):
    m = EmailMessage()
    m["Subject"], m["From"] = "Application received", "Jobs <jobs@example.org>"
    m.set_content("Thank you for applying")
    fake = FakeIMAP(bytes(m))
    monkeypatch.setitem(inbox.PROVIDERS, "example.com", "imap.example.com")
    monkeypatch.setenv("CALLBACK_IMAP_USER", "person@example.com")
    monkeypatch.setenv("CALLBACK_IMAP_PASSWORD", "app-password")
    monkeypatch.delenv("CALLBACK_IMAP_HOST", raising=False)
    got = inbox.from_imap(imap_factory=lambda host, port: (fake.calls.append((host, port)), fake)[1])
    assert got[0]["subject"] == "Application received"
    assert ("imap.example.com", 993) in fake.calls and ("select", True) in fake.calls and ("fetch", "(BODY.PEEK[]<0.300000>)") in fake.calls
    assert fake.calls[-1] == "logout"


def test_imap_not_set_up(monkeypatch):
    for k in ("CALLBACK_IMAP_USER", "CALLBACK_IMAP_PASSWORD", "CALLBACK_IMAP_HOST"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(inbox, "secret", lambda n: None)
    with pytest.raises(RuntimeError, match="connect email"):
        inbox.from_imap()


class FakeResp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_gmail_api_with_fake_opener(monkeypatch):
    import base64
    m = EmailMessage()
    m["Subject"], m["From"] = "Interview", "HR <hr@example.org>"
    m.set_content("We'd like to interview you")
    raw = base64.urlsafe_b64encode(bytes(m)).decode().rstrip("=")
    seen = []

    def opener(req, timeout=30):
        seen.append(req.full_url)
        assert req.headers["Authorization"] == "Bearer tok"
        if "format=raw" in req.full_url:
            return FakeResp(json.dumps({"raw": raw}).encode())
        return FakeResp(json.dumps({"messages": [{"id": "abc"}]}).encode())

    monkeypatch.setenv("CALLBACK_GMAIL_TOKEN", "tok")
    got = inbox.from_gmail(days=3, opener=opener)
    assert got[0]["subject"] == "Interview" and "newer_than%3A3d" in seen[0]


def test_gmail_expired_token(monkeypatch):
    def opener(req, timeout=30):
        raise urllib.error.HTTPError(req.full_url, 401, "no", {}, None)
    monkeypatch.setenv("CALLBACK_GMAIL_TOKEN", "tok")
    with pytest.raises(RuntimeError, match="expired"):
        inbox.from_gmail(opener=opener)


# ---------------------------------------------------------------- notify

def test_digest_sections_and_guidance():
    today = date(2026, 12, 16)
    rows = [{"id": "1", "company": "A", "title": "T", "status": "confirmed", "follow_up_at": "2026-12-15"},
            {"id": "2", "company": "B", "title": "U", "status": "ready", "closes_at": "2026-12-18"},
            {"id": "3", "company": "C", "title": "V", "status": "needs_you", "needs_you": "licence number"}]
    replies = [{"kind": "interview", "company": "D", "subject": "Interview"}, {"kind": "rejection", "company": "E"}]
    d = notify.digest(rows, [{"fit_score": 9, "company": "F", "title": "W"}], replies, today, guidance="step_by_step")
    for s in ("Follow-ups due", "A, T", "Closing soon", "B, U", "licence number", "interview: D", "| 9 | F | W |"):
        assert s in d
    assert "rejection" not in d and "Answer these first" in d
    assert "Answer these first" not in notify.digest(rows, [], replies, today, guidance="just_do_it")


def test_channels_from_answers():
    assert notify.channels_from({"preferences": {"alert_channel": "phone push and email"}}) == ["ntfy", "email"]
    assert notify.channels_from({"preferences": {"alert_channels": ["Slack", "telegram", "fax"]}}) == ["slack", "telegram"]


def _capture():
    sent = []

    def opener(req, timeout=15):
        sent.append((req.full_url, req.data, dict(req.headers)))
        return FakeResp(b"ok")
    return sent, opener


def test_send_each_channel(monkeypatch):
    for k, v in {"CALLBACK_NTFY_TOPIC": "my-topic", "CALLBACK_SLACK_WEBHOOK": "https://hooks.slack.test/x",
                 "CALLBACK_DISCORD_WEBHOOK": "https://discord.test/api/webhooks/1", "CALLBACK_TELEGRAM_TOKEN": "T",
                 "CALLBACK_TELEGRAM_CHAT_ID": "42"}.items():
        monkeypatch.setenv(k, v)
    sent, opener = _capture()
    res = notify.send("Title", "Body", ["push", "slack", "discord", "telegram"], opener=opener)
    assert res == {"file": True, "ntfy": True, "slack": True, "discord": True, "telegram": True}
    urls = [s[0] for s in sent]
    assert "https://ntfy.sh/my-topic" in urls and "https://api.telegram.org/botT/sendMessage" in urls
    tg = json.loads(next(s[1] for s in sent if "telegram" in s[0]))
    assert tg["chat_id"] == "42" and tg["text"].startswith("Title")


def test_send_not_set_up_and_blocked(monkeypatch):
    for k in ("CALLBACK_NTFY_TOPIC", "CALLBACK_SLACK_WEBHOOK"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(notify, "secret", lambda n: {"CALLBACK_SLACK_WEBHOOK": "https://hooks.slack.test/x"}.get(n))

    def opener(req, timeout=15):
        raise urllib.error.HTTPError(req.full_url, 429, "slow down", {}, None)
    res = notify.send("t", "b", ["ntfy", "slack", "pigeon"], opener=opener)
    assert res["ntfy"] is False and res["slack"].startswith("failed: refused with 429") and res["pigeon"] == "unknown channel"


def test_quiet_hours(monkeypatch):
    monkeypatch.setattr(notify, "secret", lambda n: "https://hooks.slack.test/x")
    sent, opener = _capture()
    late = datetime(2026, 12, 16, 23, 0)
    assert notify.send("t", "b", ["slack"], quiet="21:00-07:00", now=late, opener=opener)["slack"].startswith("held")
    assert notify.send("t", "b", ["slack"], quiet="21:00-07:00", now=late, urgent=True, opener=opener)["slack"] is True
    assert not notify.in_quiet_hours(datetime(2026, 12, 16, 12, 0), "21:00-07:00")


def test_email_self_with_fake_smtp(monkeypatch):
    for k, v in {"CALLBACK_SMTP_HOST": "smtp.test", "CALLBACK_SMTP_USER": "me@test", "CALLBACK_SMTP_PASSWORD": "p",
                 "CALLBACK_SMTP_TO": "me@test", "CALLBACK_SMTP_PORT": "465"}.items():
        monkeypatch.setenv(k, v)
    log = []

    class S:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def login(self, u, p): log.append("login")
        def send_message(self, m): log.append(m["To"])
    assert notify.email_self("Digest", "text", smtp_factory=lambda h, p: S())
    assert log == ["login", "me@test"]


def test_alert_replies_only_positive_and_matched(monkeypatch):
    monkeypatch.setattr(notify, "secret", lambda n: "https://hooks.slack.test/x")
    sent, opener = _capture()
    assert notify.alert_replies([{"kind": "rejection", "id": "1"}], ["slack"], opener=opener) is None
    assert notify.alert_replies([{"kind": "interview", "id": None}], ["slack"], opener=opener) is None
    r = notify.alert_replies([{"kind": "interview", "id": "1", "company": "A", "subject": "Interview"}], ["slack"], opener=opener)
    assert r["slack"] is True and b"interview: A" in sent[0][1]


def test_setup_status_never_shows_values(monkeypatch):
    monkeypatch.setattr(notify, "secret", lambda n: "SECRETVALUE" if n == "CALLBACK_NTFY_TOPIC" else None)
    s = notify.setup_status()
    assert s["ntfy"] == "ready" and "SECRETVALUE" not in json.dumps(s) and s["slack"].startswith("missing")


# ---------------------------------------------------------------- schedule

class Runner:
    def __init__(self, crontab=""):
        self.calls, self.crontab = [], crontab

    def __call__(self, args, **kw):
        self.calls.append(list(args))
        out = self.crontab if args[:2] == ["crontab", "-l"] else ""
        if args[:2] == ["crontab", "-"]:
            self.crontab = kw.get("input", "")

        class R:
            returncode, stdout, stderr = 0, out, ""
        return R()


def test_plan_every_kind(me, tmp_path):
    for kind in ("launchd", "systemd", "cron", "schtasks"):
        p = schedule.plan(7, 5, evening=(18, 30), kind=kind, home=tmp_path)
        assert p["kind"] == kind and "callback.schedule" in p["content"] and "evening" in p["content"]
    p = schedule.plan(7, 5, kind="systemd", home=tmp_path)
    assert "OnCalendar=*-*-* 07:05:00" in p["content"] and "CALLBACK_SCHEDULED=1" in p["content"]
    task = schedule.plan(7, 5, kind="schtasks")
    assert "/XML" in task["commands"][0] and "T07:05:00</StartBoundary>" in task["content"]
    assert "<StartWhenAvailable>true" in task["content"]  # a missed run happens later
    with pytest.raises(ValueError):
        schedule.plan(25, 0, kind="cron")


def test_install_remove_launchd(me, tmp_path):
    r = Runner()
    msg = schedule.install(7, 0, evening=(19, 0), kind="launchd", home=tmp_path, runner=r)
    plist = tmp_path / "Library" / "LaunchAgents" / "com.callback.daily.plist"
    assert plist.exists() and (tmp_path / "Library" / "LaunchAgents" / "com.callback.evening.plist").exists()
    assert ["launchctl", "load", str(plist)] in r.calls and "morning 07:00" in msg
    assert schedule.status(kind="launchd", home=tmp_path)["installed"] == ["com.callback.daily", "com.callback.evening"]
    schedule.remove(kind="launchd", home=tmp_path, runner=r)
    assert not plist.exists()


def test_install_remove_cron_keeps_other_lines(me):
    r = Runner(crontab="0 1 * * * backup.sh\n")
    schedule.install(6, 45, kind="cron", runner=r)
    assert "backup.sh" in r.crontab and "45 6-23 * * *" in r.crontab and "com.callback.daily" in r.crontab
    schedule.install(8, 0, kind="cron", runner=r)  # reinstall replaces, never duplicates
    assert r.crontab.count("com.callback.daily") == 1
    schedule.remove(kind="cron", runner=r)
    assert "com.callback" not in r.crontab and "backup.sh" in r.crontab


def test_install_systemd_and_schtasks(me, tmp_path):
    r = Runner()
    schedule.install(7, 0, kind="systemd", home=tmp_path, runner=r)
    assert (tmp_path / ".config/systemd/user/callback-daily.timer").exists()
    assert ["systemctl", "--user", "enable", "--now", "callback-daily.timer"] in r.calls
    r2 = Runner()
    schedule.install(7, 0, kind="schtasks", runner=r2)
    assert r2.calls[0][:2] == ["schtasks", "/Create"]
    schedule.remove(kind="schtasks", runner=r2)
    assert ["schtasks", "/Delete", "/F", "/TN", "com.callback.daily"] in r2.calls


def test_detect_kind():
    assert schedule.detect_kind("Darwin") == "launchd" and schedule.detect_kind("Windows") == "schtasks"
    assert schedule.detect_kind("Linux", which=lambda n: None) == "cron"
    assert schedule.detect_kind("Linux", which=lambda n: "/bin/systemctl", runner=Runner()) == "systemd"


def test_run_honours_kill_switch_and_logs(me, monkeypatch):
    r = Runner()
    schedule.stop("holiday")
    assert schedule.run("morning", runner=r) == 0 and r.calls == []
    assert any("kill switch is on" in l for l in schedule.tail())
    schedule.start()
    assert schedule.run("morning", runner=r) == 0
    assert r.calls[0][-2:] == ["daily", "--scheduled"]
    assert any("morning: end, exit 0" in l for l in schedule.tail())


def test_run_never_fills(me, monkeypatch):
    monkeypatch.setitem(schedule.JOB_COMMANDS, "sneaky", ["fill", "--yes"])
    assert schedule.run("sneaky", runner=Runner()) == 2
    with pytest.raises(ValueError):
        schedule.job_args("nope")
    monkeypatch.setenv("CALLBACK_INBOX_SOURCE", "imap; rm -rf /")
    assert schedule.job_args("evening") == ["daily", "--scheduled", "--evening"]


def test_explain_levels(me):
    p = schedule.plan(7, 0, kind="cron")
    assert "never presses Submit" in schedule.explain(p, "some_help")
    assert "awake" in schedule.explain(p, "step_by_step")
    assert len(schedule.explain(p, "just_do_it")) < 200


# ---------------------------------------------------------------- outreach

TUE_10 = datetime(2026, 12, 15, 10, 0, tzinfo=timezone.utc)


def clock_at(t):
    return lambda: t


def test_drafts_by_default_and_dry_run(me):
    it = outreach.add_draft("a@example.com", "Hi", "Body")
    assert it["status"] == "draft"
    outreach.approve([it["id"]])
    sent = []
    assert outreach.run(sender=sent.append, clock=clock_at(TUE_10))[0].startswith("Dry run")
    assert sent == [] and outreach.load()[0]["status"] == "approved"


def test_hours_and_days(me):
    it = outreach.add_draft("a@example.com", "Hi", "Body")
    outreach.approve([it["id"]])
    sat = datetime(2026, 12, 19, 10, 0, tzinfo=timezone.utc)
    night = datetime(2026, 12, 15, 22, 0, tzinfo=timezone.utc)
    assert "not a sending day" in outreach.run(dry_run=False, sender=lambda i: None, clock=clock_at(sat))[0]
    assert "outside sending hours" in outreach.run(dry_run=False, sender=lambda i: None, clock=clock_at(night))[0]
    pol = {"outreach": {"hours": "18:00-23:00", "days": "sat,sun", "timezone": "UTC"}}
    assert outreach.run(pol, dry_run=False, sender=lambda i: None, clock=clock_at(sat.replace(hour=20)))[0].startswith("Sent")


def test_spacing_is_saved_and_respected(me):
    for n in ("a", "b"):
        outreach.approve([outreach.add_draft(f"{n}@example.com", "Hi", "Body")["id"]])
    sent = []
    pol = {"outreach": {"gap_minutes": [10, 10]}}
    assert "Sent" in outreach.run(pol, dry_run=False, sender=sent.append, clock=clock_at(TUE_10))[0]
    assert "Waiting" in outreach.run(pol, dry_run=False, sender=sent.append, clock=clock_at(TUE_10 + timedelta(minutes=9)))[0]
    assert "Sent" in outreach.run(pol, dry_run=False, sender=sent.append, clock=clock_at(TUE_10 + timedelta(minutes=10)))[0]
    assert len(sent) == 2


def test_daily_caps_per_channel_and_kind(me):
    pol = {"outreach": {"gap_minutes": [0, 0], "daily_caps": {"email": 5, "email.follow_up": 1}}}
    for n in ("a", "b"):
        outreach.approve([outreach.add_draft(f"{n}@example.com", "Hi", "B", kind="follow_up")["id"]])
    assert "Sent" in outreach.run(pol, dry_run=False, sender=lambda i: None, clock=clock_at(TUE_10))[0]
    msg = outreach.run(pol, dry_run=False, sender=lambda i: None, clock=clock_at(TUE_10 + timedelta(minutes=1)))[0]
    assert "daily cap reached" in msg


def test_same_person_spacing(me):
    pol = {"outreach": {"gap_minutes": [0, 0]}}
    for _ in range(2):
        outreach.approve([outreach.add_draft("same@example.com", "Hi", "B")["id"]])
    outreach.run(pol, dry_run=False, sender=lambda i: None, clock=clock_at(TUE_10))
    assert "less than 3 days" in outreach.run(pol, dry_run=False, sender=lambda i: None,
                                              clock=clock_at(TUE_10 + timedelta(hours=1)))[0]


def test_edit_after_approval_needs_new_yes(me):
    it = outreach.add_draft("a@example.com", "Hi", "Body")
    outreach.approve([it["id"]])
    items = outreach.load()
    items[0]["body"] = "Changed behind the approval"
    outreach.save(items)
    assert "Nothing approved" in outreach.run(dry_run=False, sender=lambda i: None, clock=clock_at(TUE_10))[0]
    it2 = outreach.add_draft("b@example.com", "Hi", "Body")
    outreach.approve([it2["id"]])
    assert outreach.edit(it2["id"], body="new")["status"] == "draft"


def test_warning_stops_everything(me):
    for n in ("a", "b"):
        outreach.approve([outreach.add_draft(f"{n}@example.com", "Hi", "Body")["id"]])

    def sender(i):
        raise outreach.OutreachWarning("weekly limit reached")
    msg = outreach.run(dry_run=False, sender=sender, clock=clock_at(TUE_10))[0]
    assert msg.startswith("Stopped all outreach") and outreach.stop_file().exists()
    assert "outreach is stopped" in outreach.run(dry_run=False, sender=lambda i: None, clock=clock_at(TUE_10))[0]


def test_error_mentioning_429_is_a_warning(me):
    outreach.approve([outreach.add_draft("a@example.com", "Hi", "Body")["id"]])

    def sender(i):
        raise RuntimeError("SMTP said 429 too many messages")
    assert outreach.run(dry_run=False, sender=sender, clock=clock_at(TUE_10))[0].startswith("Stopped all outreach")


def test_global_kill_switch(me):
    outreach.approve([outreach.add_draft("a@example.com", "Hi", "Body")["id"]])
    schedule.stop()
    assert "kill switch" in outreach.run(dry_run=False, sender=lambda i: None, clock=clock_at(TUE_10))[0]
    schedule.start()


def test_linkedin_needs_explicit_opt_in(me):
    outreach.approve([outreach.add_draft("linkedin.com/in/someone", "", "Hello", channel="linkedin")["id"]])
    li_sent = []
    pol = {"outreach": {"daily_caps": {"linkedin": 5}}}
    msg = outreach.run(pol, {"permissions": {}}, dry_run=False, senders={"linkedin": li_sent.append}, clock=clock_at(TUE_10))[0]
    assert "risk acceptance" in msg and li_sent == []
    yes = {"permissions": {"linkedin_risk_accepted": "yes"}}
    assert "risk acceptance" in outreach.run({"outreach": {}}, yes, dry_run=False, senders={"linkedin": li_sent.append},
                                             clock=clock_at(TUE_10))[0]  # default cap 0
    assert "risk acceptance" in outreach.run(pol, yes, dry_run=False, clock=clock_at(TUE_10))[0]  # no sender supplied
    assert outreach.run(pol, yes, dry_run=False, senders={"linkedin": li_sent.append}, clock=clock_at(TUE_10))[0].startswith("Sent")
    assert len(li_sent) == 1


def test_drop_and_summary(me):
    a = outreach.add_draft("a@example.com", "Hi", "Body")
    outreach.drop([a["id"]])
    assert outreach.summary() == {"dropped": 1}
    with pytest.raises(ValueError):
        outreach.add_draft("", "s", "b")
