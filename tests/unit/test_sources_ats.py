import pytest

from _fakehttp import fixture, make
from callback.sources import ats, ats_html


def test_pinpoint_breezy_jibe():
    p = ats.parse_pinpoint({"data": [{"id": 9, "title": "Bookkeeper", "location": {"city": "Leeds", "province": "England"},
                                      "workplace_type": "onsite", "description": "<p>Books</p>",
                                      "compensation_minimum": 30000, "compensation_maximum": 34000,
                                      "compensation_currency": "GBP"}]}, "acme", "Acme")
    assert p[0]["url"] == "https://acme.pinpointhq.com/postings/9" and p[0]["remote"] is False
    assert p[0]["pay"] == "GBP 30000-34000" and p[0]["country"] == "GB"
    b = ats.parse_breezy([{"id": "x1", "name": "Dental Assistant", "url": "https://acme.breezy.hr/p/x1",
                           "location": {"name": "Austin, TX", "country": {"id": "us"}, "is_remote": False},
                           "type": {"name": "Full-Time"}, "published_date": "2026-12-01T00:00:00Z"}], "Acme")
    assert b[0]["country"] == "US" and b[0]["employment_type"] == "Full-Time" and b[0]["remote"] is False
    assert ats.parse_breezy({"error": "x"}, "Acme") == []
    j = ats.parse_jibe({"jobs": [{"data": {"title": "Unit Clerk", "slug": "123", "city": "Surrey", "state": "BC",
                                           "country_code": "CA", "req_id": "R1", "description": "Ward desk",
                                           "tags1": ["Casual"]}}]}, "jobs.health.example", "Health")
    assert j[0]["url"] == "https://jobs.health.example/jobs/123" and j[0]["employment_type"] == "Casual"


def test_personio_xml():
    rows = ats.parse_personio(fixture("personio.xml"), "example", "Example")
    r = rows[0]
    assert r["company"] == "Example GmbH" and r["location"] == "Berlin; Hamburg"
    assert r["url"] == "https://example.jobs.personio.de/job/555" and "Help customers" in r["description"]
    assert r["posted_at"] == "2026-12-01" and r["employment_type"] == "permanent full-time"


def test_ultipro_and_adp():
    u = ats.parse_ultipro({"opportunities": [{"Id": "abc", "Title": "Teller", "PostedDate": "2026-12-03T00:00:00Z",
                                              "RequisitionNumber": "REQ9",
                                              "Locations": [{"Address": {"City": "Burnaby", "State": {"Code": "BC"},
                                                                         "Country": {"Code": "CAN"}}}]}]},
                          "recruiting.ultipro.ca", "TEN1", "g-u-i-d", "Credit Union")
    assert u[0]["country"] == "CA" and u[0]["req_id"] == "REQ9" and "opportunityId=abc" in u[0]["url"]
    a = ats.parse_adp({"jobRequisitions": [{"itemID": "77", "requisitionTitle": "Delivery Driver", "postDate": "2026-12-02",
                                            "requisitionLocations": [{"address": {"cityName": "Tacoma",
                                                                                  "countrySubdivisionLevel1": {"codeValue": "WA"},
                                                                                  "country": {"codeValue": "us"}}}]}]},
                      "cid-1", "Movers")
    assert a[0]["location"] == "Tacoma, WA" and a[0]["country"] == "US" and "jobId=77" in a[0]["url"]


def test_detail_parsers():
    assert ats.parse_workday_detail({"jobPostingInfo": {"jobDescription": "<p>Lift 50 lb</p>"}}) == "Lift 50 lb"
    d = ats.parse_smartrecruiters_detail({"jobAd": {"sections": {"jobDescription": {"text": "<b>Drive</b>"},
                                                                 "qualifications": {"text": "Class 5"}}}})
    assert "Drive" in d and "Class 5" in d


def test_board_dispatch_and_workday_paging():
    page = {"total": 25, "jobPostings": [{"title": f"Clerk {i}", "externalPath": f"/job/X/Clerk_{i}", "postedOn": "Posted Today",
                                          "locationsText": "Seattle, WA", "bulletFields": [f"R{i}"]} for i in range(20)]}
    http, calls = make({"myworkdayjobs.com/wday/cxs/acme/Ext/jobs": page})
    rows = ats.board("workday", "acme|wd5|Ext", "Acme", http, "clerk")
    posts = [c for c in calls if c[0] == "POST"]
    assert len(posts) == 2 and b'"offset": 20' in posts[1][2] and len(rows) == 40
    assert rows[0]["url"] == "https://acme.wd5.myworkdayjobs.com/Ext/job/X/Clerk_0"


def test_board_aliases_and_by_hand():
    http, _ = make({"recruiting.ultipro.com/T/JobBoard/g/JobBoardView/LoadSearchResults": {"opportunities": [], "totalCount": 0}})
    assert ats.board("ultipro", "recruiting.ultipro.com|T|g", "Co", http) == []
    with pytest.raises(ats.ByHand):
        ats.board("taleo", "acme", "Acme", http)
    with pytest.raises(ValueError):
        ats.board("nonesuch", "x", "X", http)


def test_board_personio_breezy_pinpoint_jibe_adp():
    http, calls = make({
        "example.jobs.personio.de/xml": fixture("personio.xml"),
        "acme.breezy.hr/json": [{"id": "1", "name": "Cook", "url": "u", "location": {"name": "Leeds"}}],
        "acme.pinpointhq.com/postings.json": {"data": [{"id": 1, "title": "Nurse"}]},
        "jobs.h.example/jobs": "<html>visitor page</html>",
        "jobs.h.example/api/jobs": {"jobs": [{"data": {"title": "Porter", "slug": "p1"}}]},
        "careercenter/public/events/staffing/v1/job-requisitions?cid=c1&ccId=19000101_000001&lang=en_US":
            {"jobRequisitions": []},
        "careercenter/public/events/staffing/v1/job-requisitions?cid=c1&ccId=19000101_000001&lang=en_CA":
            {"jobRequisitions": [{"itemID": "1", "requisitionTitle": "Clerk"}]},
    })
    assert ats.board("personio", "example", "Ex", http)[0]["ats"] == "personio"
    assert ats.board("breezy", "acme", "Acme", http)[0]["title"] == "Cook"
    assert ats.board("pinpoint", "acme", "Acme", http)[0]["title"] == "Nurse"
    assert ats.board("jibe", "jobs.h.example", "Health", http, "porter")[0]["title"] == "Porter"
    assert ats.board("adp", "c1", "Co", http)[0]["title"] == "Clerk"


def test_details_for_workday_and_smartrecruiters():
    http, _ = make({
        "acme.wd5.myworkdayjobs.com/wday/cxs/acme/Ext/job/X/Clerk_1": {"jobPostingInfo": {"jobDescription": "File papers"}},
        "api.smartrecruiters.com/v1/companies/acme/postings/123": {"jobAd": {"sections": {"jobDescription": {"text": "Sell"}}}},
        "careers-x.icims.com/jobs/5/porter/job": '<div class="iCIMS_JobContent">Move patients</div>',
    })
    assert ats.details({"ats": "workday", "url": "https://acme.wd5.myworkdayjobs.com/Ext/job/X/Clerk_1"}, http) == "File papers"
    assert ats.details({"ats": "smartrecruiters", "url": "https://jobs.smartrecruiters.com/acme/123"}, http) == "Sell"
    assert ats.details({"ats": "icims", "url": "https://careers-x.icims.com/jobs/5/porter/job"}, http) == "Move patients"
    assert ats.details({"ats": "greenhouse", "url": "x"}, http) == ""
    assert ats.details({"ats": "workday", "url": "https://nowhere.example/"}, http) == ""


def test_html_families_registered():
    for fam in ats_html.FAMILIES:
        assert fam in ats.FAMILIES
