"""Measure: reply and interview rates by resume variant, route, source and lane, matured rows only, calls only on
enough data, surfaced in status and the dashboard. Synthetic rows only."""
import json
from datetime import date, timedelta

from callback import dashboard, tools

TODAY = date(2026, 12, 16)


def rows(n, replies=0, interviews=0, days_ago=30, **fields):
    out = []
    for i in range(n):
        r = {"id": f"{fields.get('source', 's')}-{fields.get('resume_variant', 'v')}-{days_ago}-{i}", "company": f"Co {i}",
             "title": "Coordinator", "url": f"https://jobs.example.org/{i}", "status": "interview" if i < interviews else "submitted",
             "submitted_at": (TODAY - timedelta(days=days_ago)).isoformat(), "verified": "yes" if i % 2 else "",
             "reply_at": (TODAY - timedelta(days=3)).isoformat() if i < replies else ""}
        r.update(fields)
        out.append(r)
    return out


def test_dimensions_and_calls():
    data = (rows(24, replies=8, interviews=3, family="marketing", resume_variant="short", source="jobbank", lane="local",
                 apply_route="mailto:jobs@example.org")
            + rows(22, replies=1, family="marketing", resume_variant="long", source="indeed", lane="remote",
                   apply_route="https://example.org/apply")
            + rows(4, replies=1, family="events", resume_variant="short", source="charityvillage", lane="local",
                   submitted_via="walk-in")
            + rows(3, family="events", source="indeed", days_ago=2))  # not matured yet
    d = tools.measure_data(data, today=TODAY)
    assert d["sent"] == 53 and d["matured"] == 50 and d["replies"] == 10 and d["positive"] == 3
    rv = {b["bucket"]: b for b in d["dims"]["resume_variant"]["buckets"]}
    assert rv["short"]["matured"] == 28 and rv["short"]["steer"] == "grow" and rv["long"]["steer"] == "cut"
    route = {b["bucket"]: b for b in d["dims"]["route"]["buckets"]}
    assert set(route) == {"email", "online", "walk_in"} and route["walk_in"]["steer"].startswith("too early")
    assert "resume variant: short" in d["calls"]["grow"] and "source: indeed" in d["calls"]["cut"]
    assert any(x.startswith("route: walk_in (n=4)") for x in d["calls"]["too early"])
    age = {b["bucket"] for b in d["dims"]["age"]["buckets"]}
    assert "0-4 business days" in age and "20+" in age
    text = tools.measure(data, today=TODAY)
    for h in ("## By resume variant", "## By route", "## By source", "## By lane", "## What to change"):
        assert h in text
    assert "| short | 28 | 28 | 9 | 32% | 3 | grow |" in text
    assert "Grow: " in text and "Change one thing at a time" in text and "without proof" in text


def test_small_sample_warns_and_never_calls():
    data = rows(6, replies=2, resume_variant="a", source="indeed") + rows(5, resume_variant="b", source="jobbank")
    text = tools.measure(data, today=TODAY)
    assert "Too early to steer" in text and "Small sample: 11 matured" in text
    assert "| grow |" not in text and "| cut |" not in text
    line = tools.measure_line(data, today=TODAY)
    assert "2 of 11 matured (18%)" in line and "Too early to steer" in line
    assert "rates show once" in tools.measure_line(rows(2, days_ago=1), today=TODAY)
    assert tools.measure_line([], today=TODAY) == ""


def test_replies_from_event_log():
    data = rows(3, resume_variant="a")
    events = [{"application_id": data[0]["id"], "at": "2026-12-01", "kind": "interview", "detail": ""},
              {"application_id": data[1]["id"], "at": "2026-12-02", "kind": "reply", "detail": ""},
              {"application_id": data[2]["id"], "at": "2026-12-02", "kind": "status", "detail": "submitted"}]
    d = tools.measure_data(data, events, today=TODAY)
    assert d["replies"] == 2 and d["positive"] == 1


def test_custom_settings_and_unset_dimensions():
    data = rows(5, replies=1, days_ago=10)
    d = tools.measure_data(data, mature_days=5, min_n=5, today=TODAY)
    assert d["matured"] == 5 and "resume_variant" not in d["dims"] and "family" not in d["dims"]
    assert d["dims"]["route"]["buckets"][0]["mature_enough"]


def test_dashboard_what_works():
    data = rows(21, replies=6, interviews=2, resume_variant="short", source="jobbank") + rows(3, resume_variant="long")
    page = dashboard.render(data, [], "Sam", today=TODAY)
    assert "By resume variant" in page and "By source" in page and "3 of 20 needed" in page and "29%" in page
    assert "By resume variant" not in dashboard.render([], [], "Sam", today=TODAY)


def test_cli_measure_and_status(me, capsys):
    from callback import cli
    from callback.tracker import open_tracker
    t = open_tracker(None)
    t.import_rows([{**r, "dedupe_key": f"co {i}|coordinator", "verified": "no"}
                   for i, r in enumerate(rows(4, replies=1, resume_variant="short", source="indeed"))])
    assert cli.main(["measure"]) == 0
    assert "## By resume variant" in capsys.readouterr().out
    assert cli.main(["measure", "--json"]) == 0
    d = json.loads(capsys.readouterr().out)
    assert d["matured"] == 4 and d["dims"]["source"]["buckets"][0]["bucket"] == "indeed"
    assert cli.main(["measure", "--save"]) == 0 and (me / "measure.md").is_file()
    capsys.readouterr()
    assert cli.main(["status"]) == 0
    assert "Replies: 1 of 4 matured" in capsys.readouterr().out
