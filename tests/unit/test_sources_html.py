from _fakehttp import fixture, make
from callback.sources import ats_html


def test_icims():
    rows = ats_html.parse_icims(fixture("icims.html"), "Health Region")
    assert [r["title"] for r in rows] == ["Medical Lab Assistant", "Porter"]
    r = rows[0]
    assert r["url"] == "https://careers-example.icims.com/jobs/1001/medical-lab-assistant/job"
    assert r["location"] == "General Hospital, Riverton" and r["req_id"] == "2026-1001"
    assert r["employment_type"] == "Casual" and rows[1]["location"] == "Lakeside"


def test_jobvite():
    rows = ats_html.parse_jobvite(fixture("jobvite.html"), "exampletire", "Example Tire")
    assert [r["title"] for r in rows] == ["Automotive Service Technician", "Tire Installer"]
    assert rows[0]["url"] == "https://jobs.jobvite.com/exampletire/job/oABC123"
    assert rows[0]["posted_at"] == "2026-12-07" and rows[0]["location"].startswith("Remote, Riverton, BC")
    assert rows[1]["country"] == "CA"


def test_neogov():
    rows = ats_html.parse_neogov(fixture("neogov.html"), "Exampletown")
    a, b = rows
    assert a["title"] == "Utility Worker" and a["company"] == "Exampletown (Public Works)"
    assert a["url"] == "https://www.governmentjobs.com/careers/exampletown/jobs/900001/utility-worker"
    assert "$28.10" in a["pay"] and a["location"] == "Exampletown, WA" and a["country"] == "US"
    assert a["posted_at"] and "water and sewer" in a["description"]
    assert b["req_id"] == "900002" and b["posted_at"]


def test_hrsmart():
    rows = ats_html.parse_hrsmart(fixture("hrsmart.html"), "examplegov", "Example Public Service")
    a, b = rows
    assert a["company"] == "Example Public Service (Parks Ministry)" and a["req_id"] == "120001"
    assert a["url"] == "https://examplegov.hua.hrsmart.com/hr/ats/Posting/view/120001"
    assert a["posted_at"] == "2026-12-14" and a["closes_at"] == "2027-01-10" and a["remote"] is False
    assert "Riverton, BC, CA; Multiple Locations" in a["location"] and a["union"] == "GEU"
    assert b["remote"] is True and b["country"] == "CA"
    assert ats_html.parse_hrsmart("<html>nothing</html>", "x", "X") == []


def test_jazzhr():
    rows = ats_html.parse_jazzhr(fixture("jazzhr.html"), "examplebakery", "Example Bakery")
    assert [r["title"] for r in rows] == ["Baker Apprentice", "Counter Staff"]
    assert rows[0]["location"] == "Riverton, OR" and rows[0]["employment_type"] == "Full Time"
    assert rows[0]["req_id"] == "Ab12Cd34" and rows[0]["country"] == "US"


def test_board_fetchers():
    http, calls = make({
        "careers-example.icims.com/jobs/search": fixture("icims.html"),
        "jobs.jobvite.com/exampletire/jobs": fixture("jobvite.html"),
        "governmentjobs.com/careers/home/index": fixture("neogov.html"),
        "examplegov.hua.hrsmart.com/hr/ats/JobSearch/viewAll": fixture("hrsmart.html"),
        "examplebakery.applytojob.com/apply": fixture("jazzhr.html"),
    })
    assert len(ats_html.board("icims", "careers-example", "H", http, "lab")) == 2
    assert "searchKeyword=lab" in calls[0][1]
    assert len(ats_html.board("jobvite", "exampletire", "T", http)) == 2
    assert len(ats_html.board("neogov", "exampletown", "Town", http)) == 2
    assert any("agency=exampletown" in c[1] for c in calls)
    assert len(ats_html.board("hrsmart", "examplegov", "Gov", http)) == 2
    assert len(ats_html.board("jazzhr", "examplebakery", "Bakery", http)) == 2


def test_detail_helpers():
    assert ats_html.detail("jobvite", '<div class="jv-job-detail-description"><p>Fix tires</p></div></div>') == "Fix tires"
    assert ats_html.detail("jazzhr", '<div id="job-description">Bake bread</div>') == "Bake bread"
