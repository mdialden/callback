import json

from _fakehttp import make
from callback.select import select_jobs
from callback.sources import ats, grow, health, run_all, screen


FAM = [{"name": "Trades", "titles": ["Maintenance Technician"], "tier": "core"}]
LEVER = [{"text": "Maintenance Technician", "hostedUrl": "https://jobs.lever.co/riverton/1", "categories": {"location": "Columbus, OH"}},
         {"text": "Accountant", "hostedUrl": "https://jobs.lever.co/riverton/2", "categories": {"location": "Columbus, OH"}}]


def row(company, link, title="Maintenance Technician", **kw):
    return {"company": company, "title": title, "apply_url": link, "url": "https://www.indeed.com/x", "source": "indeed", "location": "Columbus, OH",
            "country": "US", "title_match": "exact", **kw}


def test_learn_from_links_and_ask_for_the_rest():
    store = {}
    new, ask = grow.learn(store, [row("Riverton", "https://jobs.lever.co/riverton/1"), row("Plain Co", "https://plainco.example/jobs/1"),
                                  row("Confidential", "https://x.example/1"), row("Tal Co", "https://talco.taleo.net/careersection/1")])
    assert [e["slug"] for e in new] == ["riverton"] and [a["company"] for a in ask] == ["Plain Co"]
    assert store["taleo|talco"]["status"] == "none"
    assert grow.learn(store, [row("Riverton", "https://jobs.lever.co/riverton/9")]) == ([], [])


def test_reading_rhythm_and_retirement():
    e = {"status": "live"}
    grow.after_read(e, {"status": "ok", "found": 9}, 2)
    assert e["next_read"] == grow._day(1) and e["misses"] == "0"
    for wait in (3, 7, 14, 14):
        e["read_at"] = "2026-01-01"
        grow.after_read(e, {"status": "ok", "found": 9}, 0)
        assert e["next_read"] == grow._day(wait)
    grow.after_read(e, {"status": "error", "note": "HTTPError: HTTP 404"}, 0)
    assert e["status"] == "stale" and e["next_check"] == grow._day(30)
    b = {"status": "live"}
    grow.after_read(b, {"status": "blocked"}, 0)
    assert b["status"] == "blocked" and b["next_check"] == grow._day(7)


def test_due_is_bounded_and_hits_come_first():
    store = {f"lever|{i}": {"company": f"c{i}", "ats": "lever", "slug": str(i), "status": "live"} for i in range(80)}
    store["lever|7"].update(fits="3", read_at="2026-01-01")
    store["lever|8"]["next_read"] = "2999-01-01"
    out = grow.due(store, cap=20)
    assert len(out) == 20 and out[0]["slug"] == "7" and "8" not in [e["slug"] for e in out]


def test_run_reads_new_boards_in_the_same_search(tmp_path, monkeypatch):
    monkeypatch.setattr(grow, 'starter', lambda cc: [])
    http, _ = make({"api.lever.co/v0/postings/riverton": LEVER})
    cfg = {"families": FAM, "places": [{"center": "Columbus, OH", "country": "US", "radius": "40 km"}], "channels": {}}
    shown = [row("Riverton", "https://jobs.lever.co/riverton/1")]
    left = []

    def search(c, seen):
        if not c.get("boards"):
            seen += shown
            return [], {"indeed": {"found": 1, "kept": 0, "status": "ok", "note": ""}}
        return run_all(c, http, seen=seen, left=left)
    cfg["employers_csv"] = None
    rows, report, info = grow.run(cfg, http, tmp_path, search, read_cap=0, probe_cap=0)
    assert [r["title"] for r in rows] == ["Maintenance Technician"] and info["new"] == 1
    assert [r["title"] for r in left] == ["Accountant"]
    assert grow.load(tmp_path)["lever|riverton"]["fits"] == "1"
    assert "1 boards read" in grow.lines(tmp_path)


def test_screen_and_left_out_report():
    kept, left = screen([row("A", ""), row("B", "", title="Chef"), row("C", "", posted_at="2001-01-01")], {"families": FAM})
    assert [r["title_match"] for r in kept] == ["exact"] and len(left) == 2
    groups, text = health.left_out(left)
    assert sum(g["count"] for g in groups) == 2 and "Chef" in text and "more than 30 days" in text


def test_health_states(tmp_path):
    for n in (40, 44, 38, 41):
        health.record(tmp_path, {"indeed": {"status": "ok", "found": n}, "x": {"status": "ok", "found": 0}, "y": {"status": "ok", "found": 5}})
    health.record(tmp_path, {"indeed": {"status": "ok", "found": 2}, "x": {"status": "ok", "found": 0}, "y": {"status": "blocked", "found": 0}})
    st = {s["source"]: s["state"] for s in health.summary(tmp_path)}
    assert st == {"indeed": "quiet", "x": "quiet", "y": "blocked"}
    assert "to look at" in health.lines(tmp_path)


def test_no_board_crowds_out_the_rest_and_unclear_is_not_picked():
    def r(i, src, fit, **kw):
        return {"company": f"{src}{i}", "title": "Cook", "url": f"https://e.example/{src}/{i}", "source": src, "fit_score": fit, **kw}
    rows = [r(i, "big", 9) for i in range(20)] + [r(i, "small", 8.5) for i in range(9)] + [r(1, "far", 10, unclear=True, fit_reasons=["remote, country not clear: x"])]
    picked, rejected = select_jobs(rows, {"selection": {"daily_cap": 10}}, [])
    assert sum(p["source"] == "small" for p in picked) == 4 and len(picked) == 10
    assert any("country not clear" in x["reject_reason"] for x in rejected)


def test_oracle_and_paylocity():
    d = {"items": [{"TotalJobsCount": 1, "requisitionList": [{"Id": "7", "Title": "Nurse", "PostedDate": "2026-12-14", "PrimaryLocation": "Aurora, CO, United States",
                                                               "PrimaryLocationCountry": "US"}]}]}
    r = ats.parse_oracle(d, "x.fa.ocs.oraclecloud.com", "CX_1", "Co")[0]
    assert r["title"] == "Nurse" and r["country"] == "US" and r["url"].endswith("/sites/CX_1/job/7")
    page = "<script>window.pageData = " + json.dumps({"Jobs": [{"JobId": 5, "JobTitle": "Cook", "JobLocation": {"City": "Denver", "State": "CO", "Country": "USA"}}]}) + ";\n</script>"
    assert ats.parse_paylocity(page, "Co")[0]["location"] == "Denver, CO"


class Frame:
    def __init__(self, records=(), errors=None):
        self.records, self.attrs = list(records), {"errors": errors or {}}

    def to_dict(self, _):
        return self.records


def _scraper(monkeypatch, answer):
    import sys
    import types
    calls = []

    def scrape_jobs(**kw):
        calls.append(kw)
        return answer(kw)
    monkeypatch.setitem(sys.modules, "jobspy", types.SimpleNamespace(scrape_jobs=scrape_jobs))
    return calls


def test_a_refused_board_shows_as_blocked_and_is_not_asked_again(monkeypatch, tmp_path):
    errors = {"linkedin": "429 Client Error: Too Many Requests", "zip_recruiter": "HTTP Error 307: Temporary Redirect", "google": "no job data returned"}

    def answer(kw):
        site = kw["site_name"][0]
        return Frame([{"title": "Maintenance Technician", "company": "Riverton", "job_url": "https://e.example/1", "location": "Columbus, OH, USA"}]
                     if site == "indeed" else [], {site: errors[site]} if site in errors else {})
    calls = _scraper(monkeypatch, answer)
    http, _ = make({})
    cfg = {"families": [{"name": "Trades", "titles": ["Maintenance Technician", "HVAC Technician"]}], "places": [{"center": "Columbus, OH", "country": "US"}],
           "channels": {"general_boards": ["indeed", "linkedin", "ziprecruiter", "google"]}}
    _, report = run_all(cfg, http)
    assert {k: v["status"] for k, v in report.items()} == {"indeed": "ok", "linkedin": "blocked", "ziprecruiter": "blocked", "google": "error"}
    asked = [c["site_name"][0] for c in calls]
    assert asked.count("linkedin") == 1 and asked.count("zip_recruiter") == 1
    run_all(cfg, http)
    assert [c["site_name"][0] for c in calls].count("linkedin") == 1  # nor later in the same run
    health.record(tmp_path, report)
    assert {p["source"]: p["state"] for p in health.problems(tmp_path)} == {"linkedin": "blocked", "ziprecruiter": "blocked", "google": "failing"}


def test_a_block_midway_keeps_what_was_read(monkeypatch):
    n = []

    def answer(kw):
        n.append(1)
        row = {"title": "Maintenance Technician", "company": "Riverton", "job_url": "https://e.example/1", "location": "Columbus, OH, USA"}
        return Frame([row]) if len(n) == 1 else Frame([], {"linkedin": "status 403"})
    _scraper(monkeypatch, answer)
    http, _ = make({})
    rows, report = run_all({"families": [{"name": "T", "titles": ["Maintenance Technician", "HVAC Technician"]}], "places": [{"center": "Columbus, OH", "country": "US"}],
                            "channels": {"general_boards": ["linkedin"]}}, http)
    assert len(rows) == 1 and report["linkedin"]["status"] == "blocked" and report["linkedin"]["note"].startswith("partial")


def test_reasons_never_claim_a_skill_the_record_does_not_have():
    from callback.score import effective_policy, score_job
    pack = {"title_families": [], "keyword_weights": {"forklift": 2, "customer service": 1}}
    search = {"families": [{"name": "w", "titles": ["Warehouse Associate"]}]}
    job = {"company": "Co", "title": "Warehouse Associate", "url": "https://e.example/1", "location": "Columbus, OH", "description": "Forklift and customer service."}
    _, why, _ = score_job(job, effective_policy({}, search, {}, [], pack=pack))
    assert not any("your" in w for w in why) and "asks for forklift, customer service" in why
    _, why, _ = score_job(job, effective_policy({"scoring": {"must_have_skills": {"customer service": 1}}}, search, {}, ["Forklift"], pack=pack))
    assert "uses your forklift" in why and "asks for customer service" in why


def test_a_second_search_the_same_day_keeps_what_the_boards_showed(tmp_path):
    import json
    f = tmp_path / "raw.json"
    f.write_text(json.dumps([
        {"company": "Riverton", "title": "Maintenance Technician", "url": "https://e.example/1", "own_board": True},
        {"company": "Riverton", "title": "Payroll Clerk", "url": "https://e.example/2", "own_board": True},
        {"company": "Lakeside", "title": "Maintenance Technician", "url": "https://e.example/3"}]))
    cfg = {"families": [{"name": "T", "titles": ["Maintenance Technician"]}]}
    assert [r["url"] for r in grow.earlier_today(f, cfg)] == ["https://e.example/1"]
    assert grow.earlier_today(tmp_path / "none.json", cfg) == []
