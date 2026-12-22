"""Wellfound, Built In, Himalayas by country, Dayforce (parser and headless pull), and hiring signals.
Synthetic pages only."""
import json
import threading
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from _fakehttp import FIX, fixture, make
from conftest import free_port
from callback import build
from callback.sources import boards, catalog, dayforce, signals, universe


def test_wellfound_page():
    rows = boards.parse_wellfound(fixture("wellfound.html"))
    assert [r["title"] for r in rows] == ["Marketing Operations Manager", "Lifecycle Marketer"]  # one row per listing
    r = rows[0]
    assert r["company"] == "Example Labs" and r["url"] == "https://wellfound.com/jobs/9001-marketing-operations-manager"
    assert r["location"] == "Denver, Remote" and r["remote"] is True and r["pay"].startswith("$90k")
    assert rows[1]["location"] == "Boulder" and boards.parse_wellfound("<html></html>") == []


def test_builtin_cards():
    rows = boards.parse_builtin(fixture("builtin.html"))
    assert [(r["company"], r["title"]) for r in rows] == [("Example Co", "Growth Marketing Manager"), ("Sample Inc", "Marketing Analyst")]
    assert rows[0]["url"] == "https://builtin.com/job/growth-marketing-manager/4101" and rows[0]["pay"] == "95K-120K Annually"
    assert rows[0]["remote"] is False and rows[1]["remote"] is True and rows[0]["country"] == "US"


def test_fetch_new_boards_and_himalayas_country():
    http, calls = make({"wellfound.com/role/l/marketing-manager/denver": fixture("wellfound.html"),
                        "builtin.com/jobs": fixture("builtin.html"),
                        "himalayas.app/jobs/api/search": {"jobs": [{"title": "Marketer", "guid": "g1"}]}})
    assert boards.fetch_board("wellfound", http, "Marketing Manager", "Denver, CO")[0]["company"] == "Example Labs"
    assert len(boards.fetch_board("builtin", http, "marketing", "Denver, CO")) == 2 and "city=Denver" in calls[-1][1]
    boards.fetch_board("builtin", http, "marketing")
    assert "/jobs/remote" in calls[-1][1]
    boards.fetch_board("himalayas", http, "marketer", "", "ca")
    assert "country=CA" in calls[-1][1]
    assert catalog.source_fits("builtin", "US") and not catalog.source_fits("builtin", "CA")
    assert catalog.source_fits("wellfound", "GB")


def test_wellfound_block_is_reported_not_retried():
    from callback.http import Blocked
    http, calls = make({"wellfound.com": (403, "<html>Please enable JS and disable any ad blocker</html>")})
    with pytest.raises(Blocked):
        boards.fetch_board("wellfound", http, "designer")
    n = len(calls)
    with pytest.raises(Blocked):
        boards.fetch_board("wellfound", http, "designer")
    assert len(calls) == n  # a blocked host is not asked again this run


def test_handshake_and_niche_are_by_hand():
    names = " ".join(x["name"] for x in catalog.BY_HAND["*"])
    assert "Handshake" in names and "sign-in only" in names and "Work at a Startup" in names


def test_dayforce_parse():
    rows = dayforce.parse_search(json.loads(fixture("dayforce_search.json")), "Example Health", "examplehealth", "CANDIDATEPORTAL")
    assert rows[0]["url"] == "https://jobs.dayforcehcm.com/en-US/examplehealth/CANDIDATEPORTAL/jobs/701"
    assert rows[0]["location"] == "Denver, CO, US" and rows[0]["posted_at"] == "2026-12-10" and rows[0]["req_id"] == "R-701"
    assert rows[0]["description"] == "Plan and run email campaigns." and rows[0]["country"] == "US"
    assert rows[1]["location"] == "Boulder, CO" and rows[1]["remote"] is True and rows[1]["ats"] == "dayforce"


def test_dayforce_by_hand_without_browser():
    got, status, note = universe.pull_one({"company": "Example Health", "ats": "dayforce", "slug": "examplehealth|CANDIDATEPORTAL",
                                           "careers_url": "https://jobs.dayforcehcm.com/en-US/examplehealth/CANDIDATEPORTAL"}, None)
    assert status == "by hand" and "--browser" in note and got == []


class _Portal(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, body: bytes, ctype: str):
        self.send_response(200)
        self.send_header("content-type", ctype)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self._send((FIX / "dayforce_portal.html").read_bytes(), "text/html")

    def do_POST(self):
        self.rfile.read(int(self.headers.get("content-length") or 0))
        name = "dayforce_search2.json" if "page=2" in self.path else "dayforce_search.json"
        self._send((FIX / name).read_bytes(), "application/json")


@pytest.mark.skipif(not build.find_chrome(), reason="needs Chrome")
def test_dayforce_headless_pull(tmp_path):
    from callback import fill
    from callback.fill.cdp import Browser
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _Portal)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    port = free_port()
    proc = fill.launch(port, tmp_path / "p", headless=True)
    b = None
    try:
        b = Browser(port)
        url = f"http://127.0.0.1:{srv.server_port}/en-US/examplehealth/CANDIDATEPORTAL"
        rows = dayforce.pull("examplehealth", "CANDIDATEPORTAL", "Example Health", browser=b, url=url, sleep=lambda s: None)
        assert [r["title"] for r in rows] == ["Marketing Coordinator", "Digital Marketing Specialist", "Events Assistant"]
    finally:
        if b:
            b.close()
        if proc:
            proc.terminate()
        srv.shutdown()


def test_signal_words():
    assert signals.kind_of("Example Robotics raises $12M Series A") == "funding"
    assert signals.kind_of("Sample Analytics opens new office in Boulder") == "expansion"
    assert signals.kind_of("Why marketing teams are changing") is None
    assert signals.company_from_title("Example Robotics raises $12M Series A") == "Example Robotics"
    assert signals.company_from_title("Exclusive: Sample Analytics opens new office") == "Sample Analytics"
    assert signals.company_from_title("Raises are coming") == ""


def test_news_signals_by_region_and_date():
    http, _ = make({"news.example.org/feed": fixture("signals.rss")})
    cfg = {"places": [{"center": "Denver, CO"}, {"label": "Boulder"}], "signals": {"feeds": ["https://news.example.org/feed"]}}
    rows, rep = signals.news(cfg, http, days=30, today=date(2026, 12, 17))
    assert [r["company"] for r in rows] == ["Example Robotics", "Sample Analytics"]
    assert rows[0]["kind"] == "signal" and rows[0]["title"].startswith("(no posting) funding:")
    assert rows[1]["title"].startswith("(no posting) expansion:")
    assert rep["signals:news.example.org"]["found"] == 5 and rep["signals:news.example.org"]["kept"] == 2


def test_growth_from_own_runs(tmp_path):
    d = tmp_path / "2026-12-15"
    d.mkdir()
    rows = [{"company": "Example Co", "title": f"Role {i}", "url": f"https://x.example/{i}", "posted_at": "2026-12-14"} for i in range(3)]
    rows += [{"company": "Sample Inc", "title": "One", "url": "https://y.example/1", "posted_at": "2026-12-14"}]
    (d / "raw.json").write_text(json.dumps(rows))
    old = tmp_path / "2026-10-01"
    old.mkdir()
    (old / "raw.json").write_text(json.dumps([{"company": "Sample Inc", "title": f"R{i}", "url": f"u{i}"} for i in range(5)]))
    g = signals.growth(tmp_path, today=date(2026, 12, 17))
    assert [r["company"] for r in g] == ["Example Co"] and "3 new roles" in g[0]["title"] and g[0]["kind"] == "signal"


def test_cli_employers_signals(me, monkeypatch, capsys):
    from callback import cli
    row = signals.make_row("signals:news.example.org", company="Example Robotics", title="(no posting) funding: Example Robotics raises $12M",
                           url="https://news.example.org/a", posted_at="2026-12-14", ats="signal", kind="signal")
    monkeypatch.setattr(signals, "collect", lambda cfg, http, runs, days=30: ([row], {"signals:growth": {"found": 0, "kept": 0, "status": "ok", "note": ""}}))
    assert cli.main(["employers", "signals"]) == 0
    out = capsys.readouterr().out
    assert "Example Robotics" in out and "not postings" in out
    saved = list((me / "runs").glob("*/signals.json"))
    assert saved and json.loads(saved[0].read_text())[0]["kind"] == "signal"


def test_ycjobs_role_pages():
    rows = boards.parse_ycjobs(fixture("ycjobs.html"))
    assert [r["title"] for r in rows] == ["Founding Marketing Lead", "Growth Marketer"]  # internships left out
    assert rows[0]["url"] == "https://www.ycombinator.com/companies/example-labs/jobs/501-founding-marketing-lead"
    assert rows[0]["company"] == "Example Labs" and rows[0]["pay"] == "$120K - $150K" and "YC account" in rows[0]["apply_note"]
    assert boards.yc_role("Marketing Manager") == "marketing" and boards.yc_role("Forklift operator") == ""
    http, calls = make({"ycombinator.com/jobs/role/marketing": fixture("ycjobs.html")})
    assert len(boards.fetch_board("ycjobs", http, "Marketing Manager")) == 4 and calls[-1][1].endswith("/marketing/remote")
    n = len(calls)
    assert boards.fetch_board("ycjobs", http, "Forklift operator") == [] and len(calls) == n  # no page, no request


def test_superpath_feed():
    rows = boards.parse_superpath(fixture("superpath.rss"))
    assert [(r["company"], r["title"]) for r in rows] == [("Example Co", "Content Marketing Manager"), ("Sample Inc", "Technical Writer")]
    assert rows[0]["location"] == "Remote (US)" and rows[0]["pay"] == "$90K - $110K" and rows[0]["posted_at"] == "2026-12-14"
    http, _ = make({"jobs.superpath.co": fixture("superpath.rss")})
    assert [r["title"] for r in boards.fetch_board("superpath", http, "technical writer")] == ["Technical Writer"]


def test_startup_boards_join_by_field():
    ch = catalog.channels_for(["US"], ["remote"], fields=catalog.fields_for_packs(["marketing-ops"]))
    assert {"wellfound", "builtin", "ycjobs", "superpath"} <= set(ch["general_boards"])
    ch = catalog.channels_for(["CA"], fields=catalog.fields_for_packs(["software"]))
    assert "wellfound" in ch["general_boards"] and "builtin" not in ch["general_boards"] and "superpath" not in ch["general_boards"]
    ch = catalog.channels_for(["US"], fields=catalog.fields_for_packs(["trades"]))
    assert not set(catalog.STARTUP_BOARDS) & set(ch["general_boards"])
