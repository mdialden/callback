"""The CLI wires every module: new subcommands and flags, offline."""
import json
from datetime import datetime, timezone

from callback import cli


def _score(me, job):
    run = me / "runs" / "2026-12-16"
    run.mkdir(parents=True, exist_ok=True)
    job = {**job, "posted_at": datetime.now(timezone.utc).isoformat(), "remote": True, "location": "Remote, US", "source": "test"}
    (run / "raw.json").write_text(json.dumps([job]))
    assert cli.main(["score"]) == 0
    return run


def test_every_command_has_help(capsys):
    for name in cli.COMMANDS:
        try:
            cli.main([name, "--help"])
        except SystemExit as e:
            assert e.code == 0, name
    assert "employers" in capsys.readouterr().out


def test_packs_and_sources(capsys):
    assert cli.main(["packs"]) == 0
    out = capsys.readouterr().out
    assert "trades" in out and "transport-driving" in out
    assert cli.main(["packs", "show", "retail-hospitality"]) == 0
    assert "Title families" in capsys.readouterr().out
    assert cli.main(["packs", "show", "no-such"]) == 1
    assert cli.main(["sources", "--country", "CA"]) == 0
    out = capsys.readouterr().out
    assert "jobbank" in out and "Check these yourself" in out


def test_search_config_uses_catalog_and_pack(prof):
    prof.answers.setdefault("places", {})["countries"] = ["CA"]
    prof.answers["places"]["modes"] = ["remote"]
    prof.answers.setdefault("field", {})["pack"] = "warehouse-logistics"
    prof.search = {}
    cfg = cli.search_config(prof)
    assert "jobbank" in cfg["channels"]["government_banks"]
    assert cfg["channels"].get("remote_boards")
    tiers = {f.get("tier") for f in cfg["families"]}
    assert "core" in tiers and len(tiers) > 1


def test_score_writes_rejected_and_tiers(capsys, me, job):
    run = _score(me, job)
    assert (run / "rejected.json").is_file()
    sel = json.loads((run / "selected.json").read_text())
    assert all(p.get("selected_at") for p in sel)
    # a second run the same day does not count today's picks twice, and the role is not picked again
    assert cli.main(["score"]) == 0
    assert json.loads((run / "selected.json").read_text()) == []


def test_track_verify_export_import(capsys, me, job, tmp_path):
    _score(me, job)
    assert cli.main(["track", "verify", "1"]) == 1
    assert cli.main(["track", "verify", "1", "--proof", "email 2026-12-16: Application received"]) == 0
    assert "confirmed" in capsys.readouterr().out
    dest = tmp_path / "t.json"
    assert cli.main(["track", "export", str(dest)]) == 0 and dest.is_file()
    assert cli.main(["track", "import", str(dest)]) == 0
    assert "Imported" in capsys.readouterr().out
    assert cli.main(["track", "sync"]) == 0


def test_replies_offer_network(capsys, me, job, tmp_path):
    _score(me, job)
    assert cli.main(["replies", "draft", "1", "--kind", "follow_up"]) == 0
    assert "Marketing Operations Manager" in capsys.readouterr().out
    f = tmp_path / "offers.yaml"
    f.write_text("hours_per_week: 40\noffers:\n  - name: A\n    base: 70000\n    unit: year\n  - name: B\n    base: 80000\n    unit: year\n")
    assert cli.main(["offer", str(f), "--counter", "A"]) == 0
    out = capsys.readouterr().out
    assert "Total per year" in out
    assert cli.main(["network", "add", "Sam Lee", "--ask", "referral", "--company", "Northwind Outdoor", "--role-id", "1"]) == 0
    assert cli.main(["network", "update", "1", "--status", "asked"]) == 0
    assert cli.main(["network", "draft", "1"]) == 0
    assert "Northwind Outdoor" in capsys.readouterr().out
    assert (me / "network.csv").is_file()


def test_interview_format(capsys, me, job):
    _score(me, job)
    assert cli.main(["interview", "1", "--format", "video"]) == 0
    assert (me / "packs" / "1" / "interview.md").is_file()


def test_schedule_notify_outreach(capsys, me):
    assert cli.main(["schedule", "plan", "--kind", "cron", "--evening", "18:30"]) == 0
    out = capsys.readouterr().out
    assert "callback.schedule run" in out and "evening" in out
    assert cli.main(["notify", "--status"]) == 0
    assert "ntfy" in capsys.readouterr().out
    assert cli.main(["outreach", "draft", "--to", "hiring@example.com", "--subject", "Hello", "--body", "Short note", "--kind", "follow_up"]) == 0
    assert cli.main(["outreach", "edit", "1", "--body", "Shorter note"]) == 0
    assert cli.main(["outreach", "summary"]) == 0
    assert "draft" in capsys.readouterr().out
    assert cli.main(["outreach", "drop", "1"]) == 0


def test_inbox_codes_and_sync(capsys, me):
    box = me / "inbox"
    box.mkdir()
    now = datetime.now(timezone.utc).strftime("%a, %d %b %Y %H:%M:%S +0000")
    (box / "a.eml").write_text(f"From: Jobs <no-reply@example.com>\nSubject: Your verification code\nDate: {now}\n"
                               "Message-ID: <a1@example.com>\n\nYour verification code is 482913.\n")
    assert cli.main(["inbox", "codes", "--minutes", "30"]) == 0
    assert "482913" in capsys.readouterr().out
    assert cli.main(["inbox"]) == 0


def test_fill_refuses_on_timer(capsys, me, monkeypatch):
    monkeypatch.setenv("CALLBACK_SCHEDULED", "1")
    assert cli.main(["fill"]) == 1
    assert "never runs on a timer" in capsys.readouterr().out


def test_fill_kit_and_status(capsys, me, job):
    _score(me, job)
    assert cli.main(["fill", "status"]) == 0
    assert cli.main(["fill", "kit", "1", "--route", "email"]) == 0
    assert (me / "packs" / "1" / "apply").is_dir()


def test_answers_with_context(capsys, me):
    assert cli.main(["answers", "Are you legally entitled to work in Canada?", "--kind", "radio", "--options", "Yes|No",
                     "--country", "CA"]) == 0
    r = json.loads(capsys.readouterr().out)
    assert r["status"] in ("filled", "needs_you", "leave", "skip")


def test_employers_needs_list(capsys, me):
    assert cli.main(["employers", "build"]) == 1
    assert "templates/employers.csv" in capsys.readouterr().out


def test_proof_and_ats_passthrough(capsys, me):
    assert cli.main(["proof", "--no-pdf"]) == 0
    assert (me / "proof" / "proof.html").is_file()
    assert cli.main(["ats", str(me / "proof" / "proof.html")]) in (0, 1)
    assert "/100" in capsys.readouterr().out
