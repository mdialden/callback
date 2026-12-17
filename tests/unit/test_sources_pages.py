from _fakehttp import fixture, make
from callback.sources import pages


def test_jsonld_graph_and_trailing_comma():
    rows = pages.parse_page(fixture("careers_jsonld.html"), "https://riverton.example/careers", "Riverton Hardware")
    a, b = rows
    assert a["title"] == "Warehouse Associate" and a["url"] == "https://riverton.example/jobs/warehouse-associate"
    assert a["location"] == "Riverton, OR" and a["country"] == "US" and a["pay"] == "USD 19-22 hour"
    assert a["posted_at"] == "2026-12-10" and a["closes_at"] == "2027-01-10" and a["req_id"] == "WH-7"
    assert a["description"] == "Pick, pack and load orders." and a["employment_type"] == "FULL_TIME"
    assert b["remote"] is True and b["location"] == "Remote (USA)"


def test_posting_links_skip_nav():
    rows = pages.parse_page(fixture("careers_links.html"), "https://diner.example/careers", "Diner", kind="job",
                            default_country="CA")
    assert [r["title"] for r in rows] == ["Line Cook", "Dishwasher (part time)"]
    assert rows[0]["url"] == "https://diner.example/careers/line-cook-123" and rows[0]["country"] == "CA"


def test_read_page_follows_job_feed_not_blog_feed():
    http, calls = make({"https://local000.example/dispatch-board": fixture("dispatch_feed.html"),
                        "https://local000.example/dispatch.rss": fixture("dispatch.rss"),
                        "https://diner.example/careers": fixture("careers_links.html")})
    rows = pages.read_page("https://local000.example/dispatch-board", http, company="Local 000", kind="dispatch")
    assert rows[0]["title"].startswith("Inside Wireman") and rows[0]["kind"] == "dispatch" and rows[0]["ats"] == "site"
    assert rows[0]["company"] == "Local 000" and rows[0]["remote"] is None
    rows = pages.read_page("https://diner.example/careers", http, company="Diner")
    assert len(rows) == 2 and not any("blog.rss" in c[1] for c in calls)


def test_detail_reads_jsonld():
    http, _ = make({"https://riverton.example/jobs/warehouse-associate": fixture("careers_jsonld.html"),
                    "https://riverton.example/jobs/none": "<p>no data</p>"})
    d = pages.detail("https://riverton.example/jobs/warehouse-associate", http)
    assert d["description"].startswith("Pick") and d["location"] == "Riverton, OR"
    assert pages.detail("https://riverton.example/jobs/none", http) == {}
    assert pages.detail("https://riverton.example/jobs/missing", http) == {}
