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
