from _fakehttp import fixture, make
from callback.sources import universe


def test_csv_round_trip_with_aliases(tmp_path):
    src = tmp_path / "in.csv"
    src.write_text("Name,Website,ATS Slug,Region,Owner note\nRiverton Hardware,www.riverton.example,,OR,call Sam\n,,,,\n")
    rows = universe.load_csv(src)
    assert rows == [{"company": "Riverton Hardware", "domain": "www.riverton.example", "slug": "", "region": "OR",
                     "owner_note": "call Sam"}]
    out = tmp_path / "out.csv"
    universe.write_csv(rows, out)
    head = out.read_text().splitlines()[0]
    assert head.startswith("company,domain,careers_url,ats,slug") and head.endswith("owner_note")
    assert universe.load_csv(tmp_path / "missing.csv") == []


def test_slug_candidates_and_name_match():
    assert universe.slug_candidates("The Riverton Hardware Co.", "https://www.riverton.example/") == [
        "riverton", "rivertonhardware", "riverton-hardware-co"]
    assert universe.name_ok("Riverton Hardware Inc", "Riverton Hardware")
    assert not universe.name_ok("Acme", "Zenith Labs")


def test_probe_hit_rules():
    assert universe.probe_hit("greenhouse", {"name": "Riverton Hardware"}, "Riverton Hardware")
    assert not universe.probe_hit("greenhouse", {"name": "Somebody Else"}, "Riverton Hardware")
    assert universe.probe_hit("lever", [{"id": 1}], "X") and not universe.probe_hit("lever", [], "X")
    assert universe.probe_hit("smartrecruiters", {"totalFound": 2, "content": [{"company": {"name": "Riverton"}}]}, "Riverton")
    assert not universe.probe_hit("ashby", {"jobs": []}, "X")
    assert universe.probe_hit("breezy", [{"company": {"name": "Riverton"}}], "Riverton")


def test_probe_and_build():
    http, _ = make({
        "boards-api.greenhouse.io/v1/boards/riverton": {"name": "Riverton Hardware", "jobs": []},
        "https://www.plainco.example/careers": fixture("careers_links.html"),
        "https://www.leverco.example/careers": '<a href="https://jobs.lever.co/leverco">Jobs</a>',
    })
    assert universe.probe(http, "Riverton Hardware", "riverton.example") == ("greenhouse", "riverton")
    rows = [{"company": "Riverton Hardware", "domain": "riverton.example"},
            {"company": "Lever Co", "careers_url": "https://www.leverco.example/careers"},
            {"company": "Plain Co", "careers_url": "https://www.plainco.example/careers"},
            {"company": "Done", "ats": "lever", "slug": "done"}]
    universe.build(rows, http)
    assert (rows[0]["ats"], rows[0]["slug"], rows[0]["detected_from"]) == ("greenhouse", "riverton", "probe")
    assert (rows[1]["ats"], rows[1]["slug"]) == ("lever", "leverco")
    assert rows[2]["ats"] == "site" and rows[2]["checked_at"]
    assert "checked_at" not in rows[3]


def test_pull_one_paths():
    http, _ = make({
        "api.lever.co/v0/postings/leverco": [{"text": "Cashier", "hostedUrl": "https://jobs.lever.co/leverco/1"}],
        "https://hall.example/dispatch": fixture("dispatch_feed.html"),
        "https://hall.example/dispatch.rss": fixture("dispatch.rss"),
        "https://empty.example/jobs/list": "<p>No openings right now.</p>",
        "https://shy.example/careers": (429, "slow down"),
    })
    rows, status, _ = universe.pull_one({"company": "Lever Co", "ats": "lever", "slug": "leverco"}, http)
    assert status == "ok" and rows[0]["title"] == "Cashier" and rows[0]["lane"] == "employer"
    rows, status, _ = universe.pull_one({"company": "Local 000", "careers_url": "https://hall.example/dispatch",
                                         "kind": "union", "country": "US"}, http)
    assert status == "ok" and rows[0]["kind"] == "dispatch" and rows[0]["country"] == "US"
    _, status, note = universe.pull_one({"company": "Empty", "careers_url": "https://empty.example/jobs/list"}, http)
    assert status == "by hand" and "empty.example" in note
    _, status, _ = universe.pull_one({"company": "Shy", "careers_url": "https://shy.example/careers"}, http)
    assert status == "blocked"
    _, status, note = universe.pull_one({"company": "Big", "ats": "taleo", "slug": "big", "careers_url": "https://big.taleo.net"}, http)
    assert status == "by hand" and "Taleo" in note
    _, status, _ = universe.pull_one({"company": "Nothing"}, http)
    assert status == "error"


def test_pull_and_validate():
    http, _ = make({"api.lever.co/v0/postings/a": [{"text": "Cook", "hostedUrl": "u"}],
                    "boards-api.greenhouse.io/v1/boards/gone": (404, "gone")})
    jobs, report = universe.pull([{"company": "A", "ats": "lever", "slug": "a"}], http)
    assert jobs[0]["title"] == "Cook" and report["lever:A"]["status"] == "ok"
    rows = universe.validate([{"company": "Gone", "ats": "greenhouse", "slug": "gone"}], http)
    assert rows[0]["ats"] == "stale-greenhouse"
