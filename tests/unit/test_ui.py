"""Terminal experience: tables, guided setup, capability card, permissions, open items, plain errors."""
import json
import shutil
from datetime import date
from pathlib import Path

import pytest

from callback import cli, dashboard, ui

ROOT = Path(__file__).resolve().parents[2]
PERSONAS = ["demo-persona-lab", "demo-persona-marketing", "demo-persona-warehouse"]
ME_FILES = ["record.md", "answers.yaml", "policy.yaml", "search.yaml", "facts.yaml", "progress.md", "log.md",
            "tracker.csv", "tracker-events.csv", "employers.csv"]
CAPS = {"files": True, "web": True, "run code": True, "email": False, "browser": True, "timers": True}


def test_table_escapes_and_truncates():
    t = ui.table(["A", "B"], [["x|y", "line\nbreak"], ["z" * 100, None]], width=20)
    lines = t.splitlines()
    assert lines[0] == "| A | B |" and lines[1] == "|---|---|"
    assert "x/y" in lines[2] and "line break" in lines[2]
    assert lines[3].count("z") == 17 and "..." in lines[3]
    assert ui.table(["A"], [], empty="none") == "none"
    assert ui.cols_table([{"k": ["a", "b"]}], [("K", "k")]).endswith("| a; b |")


def test_setup_guide_levels():
    state = {k: False for k, *_ in ui.SETUP}
    state["folder"] = True
    some = ui.setup_guide(state, "some_help")
    assert some.startswith("Step 2 of 9: Check this computer") and "| 1 | Make your folder | 1 min | done |" in some
    step = ui.setup_guide(state, "step_by_step", "Block 3 of the setup questions")
    assert "Type this: python3 -m callback doctor" in step and "After that: Answer the setup questions." in step
    assert "|" not in step
    terse = ui.setup_guide(state, "just_do_it")
    assert terse.startswith("Setup 1/9 done") and terse.count("\n") == 8
    assert "Setup is done" in ui.setup_guide({k: True for k, *_ in ui.SETUP})


def test_setup_state_reads_files(tmp_path):
    me = tmp_path / "me"
    (me / "runs" / "2026-12-01").mkdir(parents=True)
    (me / "progress.md").write_text("x")
    (me / "runs" / "2026-12-01" / "raw.json").write_text("[]")
    st = ui.setup_state(me, None, [])
    assert st["folder"] and st["search"] and not st["score"] and not st["onboard"]
    st = ui.setup_state(me, None, [{"status": "submitted"}])
    assert st["track"] and st["tailor"] and st["score"] and st["search"]


@pytest.mark.parametrize("lvl", ui.LEVELS)
def test_capability_card_every_level(lvl):
    card = ui.capability_card(CAPS, {"L1": "yes", "L2": "no"}, lvl)
    head = card.splitlines()
    assert head[0] == "CALLBACK: what I can do here" and head[1].startswith("Tool: ")
    assert head[2].startswith("Can do now: files yes") and "email no" in head[2]
    assert head[3] == "Permission: L0, L1" and head[4].startswith("Recommended: L5")
    assert "/inbox" in card and card.rstrip().endswith("to see this again.")
    if lvl == "step_by_step":
        assert "permission level is" in card and "|" not in card
    elif lvl == "some_help":
        assert "| /search | L2 | needs your yes (L2) |" in card and "| /inbox | L3 | off (fallback: paste the email text) |" in card
    else:
        assert "/schedule L5?" in card and "/inbox off" in card


def test_command_state_and_permissions():
    assert ui.command_state("tailor", CAPS, {}) == "on"
    assert ui.command_state("schedule", CAPS, {"L5": "yes"}) == "on"
    assert ui.command_state("schedule", {**CAPS, "timers": False}, {"L5": "yes"}).startswith("off")
    assert ui.granted({"L2": ""}, "L2") is None and ui.granted({"L2": "no"}, "L2") is False
    t = ui.permission_table({"L1": "yes", "L3": "no"}, "some_help")
    assert "| L1 Files |" in t and "| yes |" in t and "not asked yet" in t
    assert ui.permission_table({"L1": True}, "just_do_it").startswith("Permissions: L0 yes · L1 yes · L2 not asked yet")
    assert "You have not decided yet." in ui.permission_table({}, "step_by_step")


def test_open_items_cover_every_kind():
    today = date(2026, 12, 16)
    rows = [
        {"id": "1", "company": "A", "title": "T", "status": "needs_you", "needs_you": "salary question"},
        {"id": "2", "company": "B", "title": "T", "status": "ready"},
        {"id": "3", "company": "C", "title": "T", "status": "interview"},
        {"id": "4", "company": "D", "title": "T", "status": "found", "closes_at": "2026-12-18"},
        {"id": "5", "company": "E", "title": "T", "status": "submitted", "verified": "no"},
    ]
    items = ui.open_items(rows, {"needs_you": ["pay floor"]}, {"folder": True}, [{"id": "9", "to": "x@example.com", "status": "draft"}],
                          [{"id": "1", "name": "Sam"}], [{**rows[4], "follow_up_at": "2026-12-15"}], killed=True, today=today)
    areas = [i["Area"] for i in items]
    assert areas == sorted(areas, key=["Needs you", "Due", "Ready to send", "Approve", "Setup", "Running"].index)
    text = json.dumps(items)
    for want in ("salary question", "pay floor", "Follow up #5", "interview 3", "closes 2026-12-18", "Sam", "track update 2",
                 "outreach approve 9", "no proof yet", "Step 2 of 9", "Kill switch"):
        assert want in text, want
    rep = ui.status_report(items, {"ready": 1}, "head", "step_by_step")
    assert "Start here: #1 A, T: salary question" in rep
    assert "Nothing open" in ui.status_report([], {}, "head")


def test_friendly_errors_name_the_fix(tmp_path):
    def fix(e):
        return "\n".join(ui.friendly_error(e, "search", tmp_path))
    assert "pip install pyyaml" in fix(ModuleNotFoundError("No module named 'yaml'", name="yaml"))
    assert "callback init" in fix(FileNotFoundError(2, "missing", "me/record.md"))
    assert "ls -l" in fix(PermissionError(13, "denied", "/x/y.csv"))
    assert "Put quotes" in fix(ValueError("answers.yaml is not valid YAML (bad). Quote values that contain"))
    assert "paste postings" in fix(ConnectionError("down"))
    assert "doctor" in fix(RuntimeError("odd"))
    assert "Traceback" not in fix(RuntimeError("odd"))


def test_main_turns_crash_into_fix(monkeypatch, capsys):
    def boom(a):
        raise FileNotFoundError(2, "gone", "me/search.yaml")
    monkeypatch.setattr(cli, "cmd_status", boom)
    assert cli.main(["status"]) == 1
    out = capsys.readouterr().out
    assert "me/search.yaml" in out and "Fix: python3 -m callback init" in out


@pytest.mark.parametrize("persona", PERSONAS)
def test_example_is_a_full_me_folder(persona, tmp_path, monkeypatch, capsys):
    src = ROOT / "examples" / persona
    for f in ME_FILES:
        assert (src / f).is_file(), f"{persona}: {f}"
        assert "SYNTHETIC" in (src / f).read_text(), f"{persona}: {f}"
    me = tmp_path / "me"
    shutil.copytree(src, me)
    monkeypatch.setenv("CALLBACK_ME", str(me))
    monkeypatch.setattr(ui, "detect_capabilities", lambda **k: CAPS)
    for cmd in (["status"], ["setup"], ["card"], ["track"], ["pace"], ["dashboard"]):
        assert cli.main(cmd) == 0, (persona, cmd)
    out = capsys.readouterr().out
    assert "Open items" in out and "CALLBACK: what I can do here" in out
    html = (me / "dashboard.html").read_text()
    assert "Next steps" in html and "<script" not in html


def test_dashboard_pay_and_todo():
    page = dashboard.render([], [{"company": "A", "title": "T", "fit_score": 8, "pay_min": 70000, "pay_max": 80000,
                                  "currency": "USD", "pay_unit": "yearly"}],
                           todo=[{"Area": "Due", "Item": "Follow up <#1>", "Do this": "python3 -m callback replies draft 1"}],
                           today=date(2026, 12, 16))
    assert "USD 70k-80k/yr" in page and "Follow up &lt;#1&gt;" in page and "class=todo" in page
    assert "Next steps" not in dashboard.render([], today=date(2026, 12, 16))
