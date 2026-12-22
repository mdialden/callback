"""callback next, essentials, repair: a step counts as done only when its check sees the real thing."""
import json
import shutil
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from callback import cli, essentials, install, paths, repair, schedule, steps, yamledit, yamlite
from callback.install import Part

ROOT = Path(__file__).resolve().parents[2]
GOOD_JOB = {"title": "Phlebotomist", "company": "Example Lab", "location": "Denver, CO", "url": "https://example.com/1", "fit_score": 8}


@pytest.fixture
def new(tmp_path, monkeypatch):
    """A person who has just installed: an empty me/ from the templates, a working install, no timer."""
    d = tmp_path / "me"
    monkeypatch.setenv("CALLBACK_ME", str(d))
    assert cli.main(["init"]) == 0
    monkeypatch.setattr(install, "parts", lambda force_browser=False: [Part("python", "Private Python", True, "Python 3.12, scraper 1.5.0")])
    monkeypatch.setattr(schedule, "health", lambda *a, **k: {"state": "none", "at": None, "kind": "cron", "detail": "", "folder": ""})
    return d


def essentials_done():
    assert cli.main(["essentials", "--work", "phlebotomist", "--place", "Denver, CO", "--mode", "onsite"]) == 0


def fake_run(me, day="2026-12-20", raw=None, sources=None, scored=True):
    d = me / "runs" / day
    d.mkdir(parents=True, exist_ok=True)
    (d / "raw.json").write_text(json.dumps([GOOD_JOB] if raw is None else raw))
    (d / "sources.json").write_text(json.dumps(sources or {"indeed": {"status": "ok", "found": 9}}))
    if scored:
        (d / "scored.json").write_text(json.dumps([GOOD_JOB]))
        (d / "selected.json").write_text(json.dumps([GOOD_JOB]))
    return d


def at(state):
    return state["stage"].key if state["stage"] else state["state"]


def test_order_and_first_action(new, capsys):
    v = steps.look()
    assert at(v) == "essentials" and [r["state"] for r in v["stages"]][:3] == ["done", "now", "todo"]
    capsys.readouterr()
    assert cli.main(["next", "--json"]) == 0
    j = json.loads(capsys.readouterr().out)
    assert j["finished"] is False and len(j["action"]["questions"]) == 3 and j["stage"]["number"] == 2 and j["why"]
    essentials_done()
    assert at(steps.look()) == "first_search"
    fake_run(new)
    assert at(steps.look()) == "timer"


def test_install_check_names_the_broken_part(new, monkeypatch):
    monkeypatch.setattr(install, "parts", lambda force_browser=False: [Part("python", "Private Python", False, "it does not start")])
    v = steps.look()
    assert at(v) == "install" and "does not start" in v["check"].problem and v["check"].command
    monkeypatch.setattr(install, "parts", lambda force_browser=False: [Part("python", "P", True, "ok"), Part("browser", "B", False, "none found", needed=False)])
    assert at(steps.look()) == "essentials"  # a missing browser does not hold up the first jobs


def test_receipts_are_never_trusted(new):
    r = new / "receipts"
    r.mkdir(exist_ok=True)
    for s in steps.STAGES:
        (r / f"{s.key}.json").write_text(json.dumps({"stage": s.key, "passed": True, "evidence": "trust me"}))
    assert at(steps.look()) == "essentials"
    (r / "postponed.json").write_text(json.dumps({k: "x" for k in steps.BY_KEY}))
    assert at(steps.look()) == "essentials", "a needed step cannot be postponed by editing the file"


def test_receipt_holds_the_evidence(new):
    essentials_done()
    steps.look()
    got = json.loads((new / "receipts" / "essentials.json").read_text())
    assert "phlebotomist" in got["evidence"] and got["passed"] and not (new / "receipts" / "first_search.json").exists()


@pytest.mark.parametrize("raw,sources,scored,word,command", [
    ([], {"indeed": {"status": "ok", "found": 12}}, True, "nothing that fits", "callback search --broaden"),
    ([], {"indeed": {"status": "blocked", "found": 0}, "linkedin": {"status": "error", "found": 0}}, True, "could not read any job site", "callback repair"),
    ([GOOD_JOB], {"pasted": {"status": "ok", "found": 1}}, True, "could not read any job site", "callback repair"),
    ([{"title": "X", "url": ""}], {"indeed": {"status": "ok", "found": 1}}, True, "nothing that fits", "callback search --broaden"),
    ([GOOD_JOB], {"indeed": {"status": "ok", "found": 1}}, False, "not sorted", "callback score"),
])
def test_search_fails_honestly(new, raw, sources, scored, word, command):
    essentials_done()
    fake_run(new, raw=raw, sources=sources, scored=scored)
    ck = steps.check_search(steps.Context())
    assert not ck.ok and word in ck.problem and ck.command == command


def test_search_damaged_file_and_one_later_bad_day(new):
    essentials_done()
    d = fake_run(new)
    (d / "raw.json").write_text("{not json")
    assert "damaged" in steps.check_search(steps.Context()).problem
    fake_run(new)
    fake_run(new, day="2026-12-21", raw=[], sources={"indeed": {"status": "error", "found": 0}})
    assert steps.check_search(steps.Context()).ok  # one evening offline does not undo the setup


@pytest.mark.parametrize("state,kind,word", [
    ("none", "ask", "Nothing runs"), ("moved", "command", "was moved"), ("other", "ask", "Another copy"), ("failed", "command", "does not work"),
    ("silent", "command", "does not work"), ("off", "ask", "stop switch"), ("waiting", "wait", "about to start"), ("running", "wait", "going now")])
def test_timer_states(new, monkeypatch, state, kind, word):
    monkeypatch.setattr(schedule, "health", lambda *a, **k: {"state": state, "at": (8, 30), "kind": "cron", "detail": "why", "folder": "/x"})
    ck = steps.check_timer(steps.Context())
    assert not ck.ok and ck.kind == kind and word in ck.problem


def test_postpone_and_bring_back(new, capsys):
    essentials_done()
    fake_run(new)
    assert "cannot wait" in steps.postpone("essentials")
    assert cli.main(["next", "--later", "timer"]) == 0
    v = steps.look()
    assert at(v) == "record" and v["postponed"] == ["timer"]
    assert "postponed" in steps.as_text(v, "some_help") and "Search every day" in steps.as_text(v, "just_do_it")
    cli.main(["next", "--now", "timer"])
    assert at(steps.look()) == "timer"
    for k in ("timer", "record", "answers", "application", "inbox"):
        steps.postpone(k)
    v = steps.look()
    assert v["state"] == "later" and steps.as_json(v)["finished"] and "Postponed" in steps.as_text(v)


def test_a_running_test_run_does_not_block(new, monkeypatch):
    essentials_done()
    fake_run(new)
    monkeypatch.setattr(schedule, "health", lambda *a, **k: {"state": "running", "at": (7, 0), "kind": "cron", "detail": "", "folder": ""})
    v = steps.look()
    assert at(v) == "record" and steps.as_json(v)["running"] == ["Search every day by itself"]


def test_record_check(new):
    c = steps.Context()
    assert "empty" in steps.check_record(c).problem
    shutil.copy(ROOT / "examples" / "demo-persona-lab" / "record.md", new / "record.md")
    assert steps.check_record(steps.Context()).ok


def test_answers_in_pieces_and_skipping(new):
    ck = steps.check_answers(steps.Context())
    assert not ck.ok and ck.read.endswith("5a") and len(ck.questions) == 3
    yamledit.update(new / "answers.yaml", {("identity", "legal_name"): "Sam Example", ("identity", "email"): "sam@example.com",
                                           ("identity", "phone"): "+1 303 555 0100"})
    assert steps.check_answers(steps.Context()).say.startswith("Forms ask the same things every time. Now: right to work")
    keys = [k for _, _, fs in steps.PIECES for k, _, _ in fs]
    yamledit.update(new / "answers.yaml", {("needs_you",): keys})
    ck = steps.check_answers(steps.Context())
    assert ck.ok and "left for you" in ck.evidence


def test_first_application_needs_files_or_proof(new, monkeypatch):
    c = steps.Context()
    c._rows = [{"id": "1", "title": "T", "company": "A", "status": "submitted", "verified": "no"}]
    assert not steps.check_application(c).ok, "a status alone, without a pack or a confirmation, is not enough"
    d = new / "packs" / "1"
    d.mkdir(parents=True)
    (d / "resume.html").write_text("x")
    assert "no confirmation" in steps.check_application(c).evidence
    c._rows = [{"id": "1", "title": "T", "company": "A", "status": "ready", "url": "https://example.com"}]
    monkeypatch.setattr("callback.build.find_chrome", lambda: "")  # no browser on this computer: the person's own way
    ck = steps.check_application(c)
    assert not ck.ok and ck.kind == "person" and "press Submit yourself" in ck.say


def test_first_application_with_a_browser(new, monkeypatch):
    memo = {}
    monkeypatch.setattr("callback.build.find_chrome", lambda: "/chrome")
    monkeypatch.setattr("callback.fill.apply.practice_memo", lambda d: memo)
    c = steps.Context()
    c._rows = [{"id": "1", "title": "T", "company": "A", "status": "shortlisted"}]
    ck = steps.check_application(c)
    assert ck.kind == "command" and ck.command == "callback apply --practice"
    memo["ok"] = True
    ck = steps.check_application(c)
    assert ck.kind == "ask" and "callback apply" in ck.command and "--yes" in ck.command and "press Submit yourself" in " ".join(ck.questions)
    (new / "apply").mkdir()
    (new / "apply" / "state.json").write_text(json.dumps({"roles": {"1": {"verdict": "Just Submit"}}}))
    assert steps.check_application(c).command == "callback apply --json"
    c.prof.answers["permissions"] = {"L4": False}
    assert "callback apply" not in steps.check_application(c).command  # they said no browser


def test_inbox_needs_a_read_that_worked(new):
    assert not steps.check_inbox(steps.Context()).ok
    (new / "runs").mkdir(exist_ok=True)
    (new / "runs" / "inbox-last.json").write_text(json.dumps({"ok": False, "why": "wrong app password", "messages": 0}))
    assert "wrong app password" in steps.check_inbox(steps.Context()).problem
    (new / "runs" / "inbox-last.json").write_text(json.dumps({"ok": True, "messages": 4, "at": "2026-12-20T07:00:00", "source": "imap"}))
    assert steps.check_inbox(steps.Context()).ok


def test_damaged_answers_are_a_problem_not_a_crash(new, capsys):
    (new / "answers.yaml").write_text("goal: [unclosed\n  - x: : :\n")
    v = steps.look()
    assert at(v) == "essentials" and v["check"].command
    assert cli.main(["next"]) == 0 and "Traceback" not in capsys.readouterr().out


def test_levels_change_words_not_checks(new):
    v = steps.look()
    texts = {lv: steps.as_text(v, lv) for lv in ("step_by_step", "some_help", "just_do_it")}
    assert all("callback essentials" in t for t in texts.values())
    assert len(texts["just_do_it"]) < len(texts["step_by_step"]) and "Why:" in texts["step_by_step"]


def test_a_whole_persona_reaches_finished(tmp_path, monkeypatch):
    me = tmp_path / "me"
    shutil.copytree(ROOT / "examples" / "demo-persona-lab", me)
    monkeypatch.setenv("CALLBACK_ME", str(me))
    monkeypatch.setattr(install, "parts", lambda force_browser=False: [Part("python", "P", True, "ok")])
    monkeypatch.setattr(schedule, "health", lambda *a, **k: {"state": "ok", "at": (7, 0), "kind": "cron", "detail": "ran and found 5 openings", "folder": ""})
    fake_run(me)
    seen = [at(steps.look())]
    keys = [k for _, _, fs in steps.PIECES for k, _, _ in fs]
    yamledit.update(me / "answers.yaml", {("needs_you",): keys})
    d = me / "packs" / "1"
    d.mkdir(parents=True, exist_ok=True)
    (d / "resume.html").write_text("x")
    (me / "runs" / "inbox-last.json").write_text(json.dumps({"ok": True, "messages": 2, "at": "2026-12-20T07:00:00", "source": "files"}))
    v = steps.look()
    assert v["state"] == "finished", (seen, [(r["key"], r["state"], r.get("problem")) for r in v["stages"]])
    assert steps.as_json(v)["finished"] and "All 8 steps are done" in steps.as_text(v)
    assert sorted(p.stem for p in (me / "receipts").glob("*.json")) == sorted(steps.BY_KEY)


def test_looking_at_an_example_writes_nothing(monkeypatch):
    monkeypatch.setenv("CALLBACK_ME", str(ROOT / "examples" / "demo-persona-lab"))
    steps.look()
    assert not (ROOT / "examples" / "demo-persona-lab" / "receipts").exists()


def test_no_command_marks_a_step_done():
    import argparse
    ap = argparse.ArgumentParser()
    steps.add_arguments(ap)
    flags = {o for a in ap._actions for o in a.option_strings}
    assert not flags & {"--done", "--complete", "--mark", "--skip"}


def test_guide_runs_the_steps_and_stops_when_stuck(new, monkeypatch):
    said, ran = [], []

    def run(args):
        ran.append(args)
        if args[0] == "essentials":
            essentials_done()
        return 0
    assert steps.guide(run, ask=lambda q: "", out=said.append) == 1  # daily finds nothing twice: it says so and stops
    assert ran == [["essentials"], ["daily"], ["daily"]] and "did not work twice" in said[-1]
    fake_run(new)
    assert steps.guide(run, ask=lambda q: "later", out=said.append) == 0
    text = "\n".join(said)
    assert "Your first jobs:" in text and "https://example.com/1" in text and "type: start" in text


# ---------------------------------------------------------------- essentials

@pytest.mark.parametrize("text,label,cc", [
    ("Denver, CO", "Denver, CO", "US"), ("denver, colorado", "Denver, CO", "US"), ("Denver, Colorado", "Denver, CO", "US"),
    ("Toronto, Ontario", "Toronto, ON", "CA"), ("San Diego, CA", "San Diego, CA", "US"), ("Leeds UK", "Leeds", "GB"),
    ("Berlin, Germany", "Berlin", "DE"), ("Portland, OR, USA", "Portland, OR", "US"), ("Seattle, WA", "Seattle, WA", "US")])
def test_places_that_say_their_country(text, label, cc):
    got = essentials.read_place(text)
    assert (got["label"], got["country"], got["ask"]) == (label, cc, "")


@pytest.mark.parametrize("text", ["Denver", "London", "Toronto, CA", "Perth, WA", "Georgia", "Vancouver"])
def test_places_that_need_a_question(text):
    got = essentials.read_place(text)
    assert got["country"] is None and got["ask"].startswith("Which state, province or country")


def test_essentials_asks_instead_of_guessing(new, capsys):
    before = (new / "answers.yaml").read_text()
    capsys.readouterr()
    assert cli.main(["essentials", "--work", "cook", "--place", "London", "--mode", "onsite", "--json"]) == 2
    j = json.loads(capsys.readouterr().out)
    assert j["saved"] is False and "country" in j["ask"][0]["field"] and (new / "answers.yaml").read_text() == before
    assert cli.main(["essentials", "--work", "cook", "--place", "London", "--mode", "onsite", "--country", "UK"]) == 0
    a = yamlite.load_file(new / "answers.yaml")
    assert a["places"]["countries"] == ["GB"] and a["goal"]["target_work"] == "cook" and "#" in (new / "answers.yaml").read_text()


def test_a_state_answers_the_follow_up_question():
    got = essentials.understand(["cook"], ["Portland"], ["onsite"], "Oregon")
    assert got["ok"] and got["places"] == [{"label": "Portland, OR", "country": "US"}]
    assert not essentials.understand(["cook"], ["Portland"], ["onsite"], "nowhere land")["ok"]


def test_essentials_keep_a_no(new):
    yamledit.update(new / "answers.yaml", {("permissions", "L2"): "no"})
    essentials_done()
    assert str(yamlite.load_file(new / "answers.yaml")["permissions"]["L2"]).lower() in ("no", "false")


def test_interactive_questions():
    given = iter(["cook", "London", "UK", "maybe", "hybrid"])
    got = essentials.ask_in_terminal(ask=lambda q: next(given), out=lambda *_: None)
    assert got["places"] == [{"label": "London", "country": "GB"}] and got["modes"] == ["hybrid"]

    def gone(q):
        raise EOFError
    assert essentials.ask_in_terminal(ask=gone, out=lambda *_: None) is None


def test_yamledit_keeps_comments_and_survives_odd_files(tmp_path):
    f = tmp_path / "a.yaml"
    f.write_text("# top\ngoal:\n  target_work:   # their words\n  other: 5\nplaces:\n  modes:\n    - onsite\n  # note\n  radius: 3\n")
    yamledit.update(f, {("goal", "target_work"): "a: b # c", ("places", "modes"): ["remote"], ("new", "x"): True})
    got = yamlite.load_file(f)
    assert got["goal"] == {"target_work": "a: b # c", "other": 5} and got["places"] == {"modes": ["remote"], "radius": 3} and got["new"]["x"] is True
    assert "# their words" in f.read_text() and "# note" in f.read_text()
    f.write_text("goal: {target_work: x, other: 5}\n")
    yamledit.update(f, {("goal", "target_work"): "y"})
    assert yamlite.load_file(f)["goal"] == {"target_work": "y", "other": 5}


# ---------------------------------------------------------------- timer: due, health

def rows(*spec):
    return [{"job": "morning", "by": "cron", "start": s, "end": e, "exit": x, "openings": n} for s, e, x, n in spec]


def test_is_due_once_a_day_and_catches_up():
    now = datetime(2026, 12, 21, 11, 0)
    assert schedule.is_due("morning", (7, 0), now, [])[0], "asleep at 7, awake at 11: run now"
    assert not schedule.is_due("morning", (7, 0), now, rows(("2026-12-21T07:01:00", "2026-12-21T07:03:00", 0, 5)))[0]
    assert schedule.is_due("morning", (7, 0), now, rows(("2026-12-20T07:01:00", "2026-12-20T07:03:00", 0, 5)))[0]
    assert schedule.is_due("morning", (7, 0), now, rows(("2026-12-21T07:01:00", "2026-12-21T07:03:00", 75, 0)))[0], "failed: try again"
    bad = ("2026-12-21T08:01:00", "2026-12-21T08:03:00", 75, 0)
    assert not schedule.is_due("morning", (7, 0), now, rows(*[bad] * schedule.MAX_TRIES))[0], "but not for ever"
    assert not schedule.is_due("morning", (7, 0), datetime(2026, 12, 21, 6, 0), rows(("2026-12-20T09:00:00", "2026-12-20T09:03:00", 0, 5)))[0]


class Cron:
    def __init__(self):
        self.tab = ""

    def __call__(self, args, **kw):
        if args == ["crontab", "-"]:
            self.tab = kw["input"]

        class R:
            returncode, stderr = 0, ""
            stdout = self.tab
        return R()


def test_health_needs_a_real_run_by_the_timer(tmp_path, monkeypatch):
    monkeypatch.setenv("CALLBACK_ME", str(tmp_path / "me"))
    r = Cron()

    def state(now=None):
        return schedule.health("cron", tmp_path, r, now)["state"]
    assert state() == "none"
    schedule.want_proof("cron")
    schedule.install(7, 0, kind="cron", runner=r)
    assert state() == "waiting" and state(datetime.now() + timedelta(hours=1)) == "silent"
    now = datetime.now().isoformat(timespec="seconds")
    base = {"job": "morning", "start": now, "end": now, "exit": 0, "openings": 5}
    schedule._write_ledger({**base, "by": "hand"})
    assert state() == "waiting", "a run by hand proves nothing about the timer"
    schedule._write_ledger({**base, "by": "cron", "openings": 0})
    assert state() == "failed", "a run that found nothing is not proof"
    later = (datetime.now() + timedelta(seconds=5)).isoformat(timespec="seconds")
    schedule._write_ledger({**base, "start": later, "end": later, "by": "cron"})
    assert state() == "ok"
    for n in (10, 20, 30):
        assert state() == "ok"
        t = (datetime.now() + timedelta(seconds=n)).isoformat(timespec="seconds")
        schedule._write_ledger({**base, "start": t, "end": t, "by": "cron", "exit": 75, "openings": 0, "why": "no internet"})
    assert state() == "failed", "three bad runs in a row"
    monkeypatch.setenv("CALLBACK_ME", str(tmp_path / "elsewhere"))
    assert state() in ("moved", "other")


def test_started_by_hand_is_seen():
    assert schedule._started_by("launchd", {}) == "hand" and schedule._started_by("systemd", {}) == "hand"
    assert schedule._started_by("launchd", {"XPC_SERVICE_NAME": schedule.LABEL}) == "launchd"


def test_protected_folders(monkeypatch, tmp_path):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    assert schedule.protected_folder(tmp_path / "Documents" / "callback", "Darwin") == "Documents"
    assert schedule.protected_folder(tmp_path / "callback", "Darwin") == "" and schedule.protected_folder(tmp_path / "Documents" / "c", "Linux") == ""


# ---------------------------------------------------------------- repair, daily

def test_repair_reports_and_exits_1(new, monkeypatch, capsys):
    monkeypatch.setattr(repair, "fix", lambda p, out=print: False)
    assert repair.command(type("A", (), {"json": False, "check": True, "offline": True})()) == 0
    (new / "search.yaml").write_text("places: [broken\n  x: : :\n")
    capsys.readouterr()
    assert cli.main(["repair", "--offline", "--check", "--json"]) == 1
    j = json.loads(capsys.readouterr().out)
    assert not j["ok"] and any("search.yaml" in c["title"] and not c["ok"] for c in j["checks"])


def test_repair_sets_damaged_results_aside(new):
    d = fake_run(new)
    (d / "scored.json").write_text("{broken")
    assert cli.main(["repair", "--offline"]) == 0
    assert (d / "scored.json.damaged").exists() and not (d / "scored.json").exists()


def test_repair_never_puts_back_a_removed_timer(new, monkeypatch):
    monkeypatch.setattr(schedule, "install", lambda *a, **k: pytest.fail("installed a timer nobody asked for"))
    r = new / "receipts"
    r.mkdir(exist_ok=True)
    (r / "timer.json").write_text("{}")
    p = repair.check_timer()
    assert not p.ok and not p.needed and not p.fixer
    assert cli.main(["repair", "--offline"]) == 0
    schedule.remove("cron", runner=Cron())
    assert repair.check_timer() is None


def test_repair_says_a_blocked_board_is_not_the_persons_fault(new, monkeypatch):
    from callback.sources import jobspy_boards
    monkeypatch.setattr(jobspy_boards, "available", lambda: True)

    def down(*a, **k):
        raise ConnectionError("429")
    monkeypatch.setattr(jobspy_boards, "search", down)
    p = repair.check_scraper(None)
    assert not p.ok and not p.needed and "nothing to do" in p.fix


def test_doctor_calls_the_scraper_needed(new, monkeypatch, capsys):
    from callback.sources import jobspy_boards
    monkeypatch.setattr(jobspy_boards, "available", lambda: False)
    cli.main(["doctor"])
    out = capsys.readouterr().out
    assert "NEEDED: callback repair" in out and "pip install python-jobspy" not in out


def test_daily_reports_failure(new, monkeypatch):
    essentials_done()
    monkeypatch.setattr(cli, "cmd_search", lambda a: 1)
    assert cli.main(["daily"]) == 1


def test_timer_needs_a_yes_and_respects_a_no(new, monkeypatch, capsys):
    called = []
    monkeypatch.setattr(schedule, "install", lambda *a, **k: called.append(1) or "Installed (cron): x")
    monkeypatch.setattr(schedule, "ask_for_proof", lambda *a, **k: "")
    assert cli.main(["schedule", "install"]) == 1 and not called
    yamledit.update(new / "answers.yaml", {("permissions", "L5"): "no"})
    assert cli.main(["schedule", "install", "--yes"]) == 1 and not called
    yamledit.update(new / "answers.yaml", {("permissions", "L5"): None})
    assert cli.main(["schedule", "install", "--yes"]) == 0 and called
    assert yamlite.load_file(new / "answers.yaml")["permissions"]["L5"] in ("yes", True)


def test_me_flag_picks_the_folder(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("CALLBACK_ME", str(tmp_path / "none"))
    assert cli.main(["--me", str(ROOT / "examples" / "demo-persona-lab"), "track"]) == 0


def test_the_time_of_the_timer_is_read_back_from_every_kind():
    for h, m in ((6, 45), (23, 5)):
        for text in (schedule.launchd_plist(h, m), schedule.cron_line(h, m), schedule.systemd_units(h, m)["service"], schedule.task_xml(h, m)):
            assert schedule._set_time(text) == (h, m)


def test_a_file_is_never_seen_half_written(tmp_path):
    """The page and `callback next` read a run's files while the timer's search writes them."""
    f, text, stop = tmp_path / "raw.json", json.dumps([{"title": "x" * 900}] * 900), tmp_path / "stop"
    paths.write_whole(f, text)
    # another program, as in real life: two threads of one program take turns in a way that keeps the file open on Windows
    reader = """import json, sys, pathlib
f, stop, bad, good = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2]), 0, 0
while not stop.exists():
    try:
        json.loads(f.read_text(encoding="utf-8"))
        good += 1
        if good == 1:
            print("reading", flush=True)
    except ValueError:
        bad += 1
    except OSError:
        pass  # Windows, in the moment of the change
print(bad)"""
    p = subprocess.Popen([sys.executable, "-c", reader, str(f), str(stop)], stdout=subprocess.PIPE, text=True)
    try:
        assert p.stdout.readline().strip() == "reading"
        for _ in range(150):
            paths.write_whole(f, text)
        stop.touch()
        assert p.communicate(timeout=60)[0].strip() == "0"
    finally:
        p.kill()
    assert sorted(x.name for x in tmp_path.iterdir()) == ["raw.json", "stop"]


# ---------------------------------------------------------------- a finished search, then a bad one the same day

FOUND = {**GOOD_JOB, "source": "indeed", "country": "US", "description": "Draw blood."}
GOOD, DOWN = {"indeed": {"status": "ok", "found": 9, "kept": 1}}, {"indeed": {"status": "error", "found": 0, "kept": 0}, "board x": {"status": "blocked", "found": 0, "kept": 0}}


@pytest.fixture
def searches(new, monkeypatch):
    """Real `callback search` and `callback daily`, with the job sites replaced by what each test puts in the list."""
    from callback import sources
    essentials_done()
    answers = []
    monkeypatch.setattr(sources, "run_all", lambda *a, **k: tuple(json.loads(json.dumps(answers.pop(0)))))
    return answers


def _day(me):
    return next(d for d in (me / "runs").iterdir() if (d / "raw.json").is_file())


def test_a_failed_search_the_same_day_does_not_undo_the_first(new, searches, capsys):
    searches += [([FOUND], GOOD), ([], DOWN), ([FOUND], GOOD)]
    assert cli.main(["daily", "--minutes", "0"]) == 0
    assert at(steps.look()) == "timer" and steps.look()["also"] is None
    before = {f.name: f.read_text() for f in _day(new).glob("s*.json")} | {"raw.json": (_day(new) / "raw.json").read_text()}
    assert json.loads(before["selected.json"])

    assert cli.main(["daily", "--minutes", "0"]) == 1, "a search that reads nothing is a failure"
    assert {n: (_day(new) / n).read_text() for n in before} == before, "the jobs found earlier today are still there"
    v = steps.look()
    assert at(v) == "timer" and "indeed (error)" in v["also"].problem
    assert steps.as_json(v)["also"]["command"] == "callback repair" and steps.as_json(v)["stages"][2]["state"] == "done"
    for lvl in ("step_by_step", "some_help", "just_do_it"):
        assert "Also: The last search could not read any job site" in steps.as_text(v, lvl)
    assert ("callback repair" in dict((b, a) for a, b in steps.open_items(v))) and "could not read" in steps.hook_text(v)

    assert cli.main(["search", "--minutes", "0"]) == 0
    assert steps.look()["also"] is None, "a good search clears the problem"


def test_a_search_that_finds_nothing_the_same_day_does_not_undo_the_first(new, searches):
    searches += [([FOUND], GOOD), ([], GOOD)]
    assert cli.main(["daily", "--minutes", "0"]) == 0 and cli.main(["daily", "--minutes", "0"]) == 0
    assert json.loads((_day(new) / "raw.json").read_text()) == [], "other words, other results: the new ones count"
    v = steps.look()
    assert at(v) == "timer" and "nothing that fits" in v["also"].problem and _day(new).name in v["stages"][2]["evidence"]


def test_a_first_search_that_fails_is_still_not_done(new, searches):
    searches += [([], DOWN)]
    cli.main(["search", "--minutes", "0"])
    v = steps.look()
    assert at(v) == "first_search" and "could not read" in v["check"].problem and v["also"] is None


def test_a_failed_search_on_a_later_day_is_told_too(new):
    essentials_done()
    fake_run(new)
    fake_run(new, day="2026-12-21", raw=[], sources=DOWN)
    v = steps.look()
    assert at(v) == "timer" and "indeed (error)" in v["also"].problem
