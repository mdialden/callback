import json

from callback import cli


def test_help_and_doctor(capsys, me):
    assert cli.main([]) == 0
    assert cli.main(["doctor"]) == 0
    assert "Python" in capsys.readouterr().out


def test_score_tailor_track_dashboard(capsys, me, job):
    run = me / "runs" / "2026-12-16"
    run.mkdir(parents=True)
    from datetime import datetime, timezone
    job = {**job, "posted_at": datetime.now(timezone.utc).isoformat(), "remote": True, "location": "Remote, US", "source": "test"}
    (run / "raw.json").write_text(json.dumps([job]))
    assert cli.main(["score"]) == 0
    assert cli.main(["track"]) == 0
    out = capsys.readouterr().out
    assert "Northwind Outdoor" in out
    rc = cli.main(["tailor", "1", "--no-pdf"])
    assert rc in (0, 2)
    assert (me / "packs" / "1" / "claims.md").is_file()
    assert cli.main(["dashboard"]) == 0 and (me / "dashboard.html").is_file()
    assert cli.main(["status"]) == 0
    assert cli.main(["track", "update", "1", "--set", "status=submitted", "submitted_at=2026-12-16"]) == 0


def test_no_me(capsys, tmp_path, monkeypatch):
    monkeypatch.setenv("CALLBACK_ME", str(tmp_path / "none"))
    assert cli.main(["status"]) == 1
    assert "init" in capsys.readouterr().out
