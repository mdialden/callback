from datetime import datetime, timezone

from callback.sources import ats, boards, detect, pasted
from callback.sources.base import infer_country, infer_remote, iso_date, strip_html


def test_greenhouse_and_lever():
    gh = ats.parse_greenhouse({"jobs": [{"title": "Line Cook", "location": {"name": "Toronto, ON"}, "absolute_url": "https://x/1",
                                         "first_published": "2026-12-01T10:00:00Z", "content": "&lt;p&gt;Cook&lt;/p&gt;", "id": 5}]}, "Acme")
    assert gh[0]["title"] == "Line Cook" and gh[0]["ats"] == "greenhouse" and gh[0]["country"] == "CA"
    assert gh[0]["posted_at"].startswith("2026-12-01")
    lv = ats.parse_lever([{"text": "Electrician", "categories": {"location": "Austin, TX"}, "hostedUrl": "https://l/1",
                           "applyUrl": "https://l/1/apply", "createdAt": 1764583200000, "descriptionPlain": "Wire",
                           "workplaceType": "remote", "id": "a"}], "Volt")
    assert lv[0]["apply_url"].endswith("/apply") and lv[0]["remote"] is True


def test_ashby_unlisted_skipped():
    rows = ats.parse_ashby({"jobs": [{"title": "A", "isListed": False}, {"title": "B", "jobUrl": "u", "isRemote": True}]}, "Co")
    assert [r["title"] for r in rows] == ["B"] and rows[0]["remote"] is True


def test_remote_boards():
    r = boards.parse_remotive({"jobs": [{"company_name": "C", "title": "T", "url": "u", "publication_date": "2026-12-10T00:00:00"}]})
    assert r[0]["remote"] is True and r[0]["company"] == "C"
    ok = boards.parse_remoteok([{"legal": "x"}, {"position": "Ops", "company": "R", "url": "u", "salary_min": 1, "salary_max": 2}])
    assert len(ok) == 1 and ok[0]["pay"] == "USD 1-2"


def test_rss_company_split():
    xml = """<rss><channel><item><title>Acme: Support Agent</title><link>https://w/1</link>
    <pubDate>Tue, 15 Dec 2026 10:00:00 +0000</pubDate><description>Help people</description></item></channel></rss>"""
    r = boards.parse_rss(xml, "weworkremotely")
    assert r[0]["company"] == "Acme" and r[0]["title"] == "Support Agent"


def test_detect_ats():
    assert detect.detect_in_text("https://boards.greenhouse.io/acme/jobs/123")[0] == "greenhouse"
    assert detect.detect_in_text("https://jobs.lever.co/volt/abc")[0] == "lever"
    assert detect.detect_in_text("https://example.com/careers") is None


def test_base_helpers():
    assert strip_html("<p>A&amp;B</p>") == "A&B"
    assert infer_country("Vancouver, BC") == "CA"
    assert infer_remote("Fully remote role") is True
    assert iso_date(1764583200000).startswith("2025-12-01") or iso_date(1764583200000).startswith("2025-12")


def test_pasted(tmp_path):
    (tmp_path / "a.txt").write_text("Title: Forklift Operator\nCompany: Depot Co\nLocation: Surrey, BC\n\nDrive forklifts.")
    rows = pasted.load_dir(tmp_path)
    assert rows[0]["title"] == "Forklift Operator" and rows[0]["company"] == "Depot Co"
