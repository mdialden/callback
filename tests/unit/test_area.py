"""The person moves the search: untouched picks from before step aside with a reason, and come back when the search does."""
import json

import pytest

from callback import area, cli, dashboard, install, mcp, outreach, paths, schedule, steps
from callback.install import Part
from callback.tracker import open_tracker

DENVER = {"title": "Phlebotomist", "company": "Example Lab", "location": "Denver, CO", "country": "US", "source": "indeed", "pay": "$22 - $26 an hour",
          "url": "https://example.com/denver", "fit_score": 8, "description": "Draw blood."}


def place(where, mode="onsite"):
    assert cli.main(["essentials", "--work", "phlebotomist", "--place", where, "--mode", mode]) == 0


@pytest.fixture
def me(tmp_path, monkeypatch):
    d = tmp_path / "me"
    monkeypatch.setenv("CALLBACK_ME", str(d))
    monkeypatch.setattr(install, "parts", lambda force_browser=False: [Part("python", "Private Python", True, "ok")])
    monkeypatch.setattr(schedule, "health", lambda *a, **k: {"state": "none", "at": None, "kind": "cron", "detail": "", "folder": ""})
    assert cli.main(["init"]) == 0
    place("Denver, CO")
    return d


def score(me, jobs, day="2026-12-20"):
    d = me / "runs" / day
    d.mkdir(parents=True, exist_ok=True)
    (d / "raw.json").write_text(json.dumps(jobs))
    (d / "sources.json").write_text(json.dumps({"indeed": {"status": "ok", "found": len(jobs)}}))
    assert cli.main(["score", "--file", str(d / "raw.json")]) == 0
    return json.loads((d / "selected.json").read_text())


def state():
    return {r["company"]: r["status"] for r in open_tracker(None).rows()}


def employers(n):
    return [{**DENVER, "company": f"Example Lab {c}", "url": f"https://example.com/{c}"} for c in "ABCDEFGHIJKLMNOP"[:n]]


def test_untouched_picks_step_aside_and_come_back(me, capsys):
    assert [j["company"] for j in score(me, [DENVER])] == ["Example Lab"]
    before = open_tracker(None).rows()
    place("Phoenix, AZ")
    assert state() == {"Example Lab": "outside_area"}
    capsys.readouterr()
    cli.main(["track"])
    text = capsys.readouterr().out
    assert "Phlebotomist" not in text and "1 earlier pick is set aside" in text
    cli.main(["track", "--status", "outside_area"])
    text = capsys.readouterr().out
    assert "Phlebotomist" in text and "Denver, CO is outside the area you search now" in text
    cli.main(["status"])
    assert "set aside" in capsys.readouterr().out
    place("Denver, CO")
    assert open_tracker(None).rows() == before, "the row comes back whole"
    assert [e["kind"] for e in open_tracker(None).events()] == ["found", "area", "area"]


def test_nothing_shows_a_set_aside_pick_as_open_or_recommended(me, monkeypatch):
    score(me, [{**DENVER, "dedupe_key": "example lab|phlebotomist", "closes_at": "2099-01-01"}])
    place("Phoenix, AZ")
    rows = open_tracker(None).rows()
    assert dashboard.latest_matches() and dashboard.latest_matches(rows) == []
    assert "Example Lab" not in dashboard.render(rows, dashboard.latest_matches(rows))
    assert "No jobs yet" in mcp.t_todays_jobs() and mcp.t_applications() == "None."
    assert steps.Context().open_rows == [] and steps.top_jobs(steps.Context()) == []
    cli.main(["digest"])
    assert "Example Lab" not in next(paths.me("digest").glob("*.md")).read_text()


def test_the_move_is_noticed_when_the_file_was_edited_by_hand(me):
    score(me, [DENVER])
    for f in ("answers.yaml", "search.yaml"):
        p = me / f
        p.write_text(p.read_text().replace("Denver, CO", "Phoenix, AZ"))
    cli.main(["next"])
    assert state() == {"Example Lab": "outside_area"}


def _by_status(s):
    return lambda i, me: open_tracker(None).update(i, status=s)


def _file(name, text="x"):
    def do(i, me):
        f = me / name.format(i)
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text.replace("ROLE", i))
    return do


@pytest.mark.parametrize("act", [
    *[_by_status(s) for s in ("shortlisted", "packed", "ready", "filled", "needs_you", "submitted", "interview", "rejected", "skipped")],
    lambda i, me: open_tracker(None).update(i, notes="$22 - $26 an hour. My cousin works there"),
    lambda i, me: open_tracker(None).update(i, contact="someone@example.com"),
    lambda i, me: open_tracker(None).update(i, title="Phlebotomist, nights"),
    lambda i, me: open_tracker(None).update(i, status="found"),
    lambda i, me: outreach.add_draft("jobs@example.com", "Hello", "Hello", job_id=i),
    _file("packs/{}/posting.txt"),
    _file("apply/state.json", '{"roles": {"ROLE": {"verdict": "Waiting"}}}'),
])
def test_anything_the_person_worked_on_stays(me, act):
    rid = score(me, [DENVER])[0]["id"]
    act(rid, me)
    was = state()
    place("Phoenix, AZ")
    assert state() == was


def test_a_better_score_from_the_search_is_not_the_persons_work(me):
    score(me, [DENVER])
    open_tracker(None).upsert([{**DENVER, "fit_score": 9}])
    assert [e["kind"] for e in open_tracker(None).events()] == ["found", "update"]
    place("Phoenix, AZ")
    assert state() == {"Example Lab": "outside_area"}


def test_a_note_written_in_a_spreadsheet_counts(me):
    score(me, [DENVER])
    f = me / "tracker.csv"
    text = f.read_text()
    assert "$22 to $26 an hour" in text
    f.write_text(text.replace("$22 to $26 an hour", "call them on Monday"))
    place("Phoenix, AZ")
    assert state() == {"Example Lab": "found"}


def test_a_role_the_person_added_stays(me):
    cli.main(["track", "add", "--company", "Example Clinic", "--title", "Phlebotomist"])
    place("Phoenix, AZ")
    assert state() == {"Example Clinic": "found"}


def test_working_on_a_set_aside_pick_opens_it_for_good(me):
    rid = score(me, [DENVER])[0]["id"]
    place("Phoenix, AZ")
    open_tracker(None).update(rid, notes="I would move for this one")
    cli.main(["status"])
    assert state() == {"Example Lab": "found"}


def test_adding_a_set_aside_role_by_hand_opens_it(me, capsys):
    score(me, [DENVER])
    place("Phoenix, AZ")
    cli.main(["track", "add", "--company", "Example Lab", "--title", "Phlebotomist"])
    assert "open again" in capsys.readouterr().out
    cli.main(["status"])
    assert state() == {"Example Lab": "found"} and open_tracker(None).rows()[0]["location"] == "Denver, CO"


def test_picks_still_near_and_places_that_say_nothing_stay(me):
    score(me, [DENVER, {**DENVER, "company": "Example Two", "location": "Aurora, CO", "url": "https://example.com/2"}])
    tr = open_tracker(None)
    rows = tr.rows()
    rows[1]["location"] = ""
    tr._save_rows(rows)
    place("Aurora, CO")
    assert set(state().values()) == {"found"}
    place("Phoenix, AZ")
    assert sorted(state().values()) == ["found", "outside_area"]


def test_remote_picks_follow_the_country_not_the_town(me):
    place("Denver, CO", "any")
    far = {**DENVER, "location": "Remote, US", "remote": True}
    listed = {**far, "company": "Example Two", "location": "Remote (Germany)", "allowed_locations": ["Germany", "United States"], "url": "https://example.com/2"}
    assert len(score(me, [far, listed])) == 2
    place("Phoenix, AZ", "any")
    assert set(state().values()) == {"found"}
    place("Phoenix, AZ", "onsite")
    assert set(state().values()) == {"outside_area"}


def test_the_new_area_gets_its_own_picks(me):
    """The same employer and title in the new town is a new job, and old picks do not use up the weekly limit."""
    (me / "policy.yaml").write_text((me / "policy.yaml").read_text() + "\nselection:\n  weekly_target: 2\n  min_score: 5\n")
    assert len(score(me, employers(4), day="2026-12-20")) == 2
    place("Phoenix, AZ")
    new = [{**j, "location": "Phoenix, AZ", "url": j["url"] + "-phx"} for j in employers(4)]
    got = score(me, new, day="2026-12-21")
    assert len(got) == 2 and all(j["id"] for j in got)
    rows = open_tracker(None).rows()
    for j in got:
        r = next(r for r in rows if r["id"] == j["id"])
        assert r["status"] == "found" and r["location"] == "Phoenix, AZ" and r["url"] == j["url"]
    assert len({r["dedupe_key"] for r in rows}) == len(rows)


def test_every_kind_of_tracker_can_set_aside(tmp_path):
    from callback.tracker import CsvTracker, SqliteTracker
    for tr in (CsvTracker(tmp_path / "t.csv"), SqliteTracker(tmp_path / "t.sqlite")):
        rid = tr.add([DENVER])[0]["id"]
        tr.set_area({rid: ("outside_area", "set aside: test")})
        assert tr.get(rid)["status"] == "outside_area" and tr.events()[-1]["detail"] == "set aside: test"


def test_a_made_up_person_is_never_changed(monkeypatch):
    monkeypatch.setenv("CALLBACK_ME", str(paths.ROOT / "examples" / "demo-persona-lab"))
    assert area.follow() == {}
