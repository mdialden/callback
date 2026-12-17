import pytest

from _fakehttp import fixture, make
from callback.sources import boards


def test_himalayas_and_jobicy():
    h = boards.parse_himalayas({"jobs": [{"title": "Support Specialist", "companyName": "Co", "minSalary": 50000,
                                          "maxSalary": 60000, "currency": "USD", "salaryPeriod": "annual",
                                          "locationRestrictions": ["United States"], "pubDate": 1797477465,
                                          "guid": "https://himalayas.app/companies/co/jobs/support",
                                          "applicationLink": "https://himalayas.app/apply", "employmentType": "Full Time"}]})
    r = h[0]
    assert r["remote"] is True and r["location"] == "Remote (United States)" and r["country"] == "US"
    assert r["pay"] == "USD 50000-60000 annual" and r["posted_at"].startswith("2026")
    j = boards.parse_jobicy({"jobs": [{"id": 1, "url": "https://jobicy.com/jobs/1", "jobTitle": "Bookkeeper",
                                       "companyName": "Ledger", "jobGeo": "Canada", "jobType": ["Part-Time"],
                                       "pubDate": "2026-12-15 10:00:00", "annualSalaryMin": 40000, "annualSalaryMax": 45000,
                                       "salaryCurrency": "CAD"}]})
    assert j[0]["location"] == "Remote (Canada)" and j[0]["employment_type"] == "Part-Time" and j[0]["country"] == "CA"


def test_nhs_jobbank_charityvillage():
    n = boards.parse_nhsjobs(fixture("nhs.xml"))[0]
    assert n["company"] == "Example NHS Trust" and n["closes_at"] == "2026-12-20" and n["country"] == "GB"
    assert n["pay"].startswith("£24000") and n["req_id"] == "X-26-001"
    jb = boards.parse_jobbank(fixture("jobbank.html"))[0]
    assert jb["title"] == "forklift operator" and jb["company"] == "Riverton Logistics Ltd."
    assert jb["location"] == "Surrey (BC)" and jb["direct_apply"] is True and jb["posted_at"] == "2026-12-12"
    cv = boards.parse_charityvillage(fixture("charityvillage.html"))[0]
    assert cv["company"] == "Riverton Food Bank" and cv["closes_at"] == "2027-01-12" and cv["country"] == "CA"
    assert boards.parse_charityvillage("<html></html>") == []


def test_adzuna_and_jooble():
    a = boards.parse_adzuna({"results": [{"id": "9", "title": "Electrician", "company": {"display_name": "Sparks"},
                                          "location": {"display_name": "Perth, Western Australia"},
                                          "redirect_url": "https://adzuna.example/9", "created": "2026-12-10T00:00:00Z",
                                          "salary_min": 90000, "salary_max": 100000, "salary_is_predicted": "1",
                                          "contract_time": "full_time"}]}, "AU")
    assert a[0]["country"] == "AU" and a[0]["pay"] == "90000-100000 (estimated)"
    j = boards.parse_jooble({"jobs": [{"title": "<b>Cook</b>", "company": "Diner", "location": "Leeds", "link": "u",
                                       "updated": "2026-12-01T00:00:00", "id": 3}]}, "GB")
    assert j[0]["title"] == "Cook" and j[0]["country"] == "GB"


def test_keys_are_reported(monkeypatch):
    for k in ("ADZUNA_APP_ID", "ADZUNA_APP_KEY", "JOOBLE_API_KEY", "USAJOBS_API_KEY", "USAJOBS_EMAIL"):
        monkeypatch.delenv(k, raising=False)
    http, calls = make({})
    for name in ("adzuna", "jooble", "usajobs"):
        with pytest.raises(boards.NeedsKey):
            boards.fetch_board(name, http, "cook", "Leeds", "GB")
    assert calls == []


def test_adzuna_fetch_uses_country(monkeypatch):
    monkeypatch.setenv("ADZUNA_APP_ID", "id")
    monkeypatch.setenv("ADZUNA_APP_KEY", "key")
    http, calls = make({"api.adzuna.com/v1/api/jobs/gb/search/1": {"results": [{"id": 1, "title": "Cook"}]}})
    rows = boards.fetch_board("adzuna", http, "cook", "Leeds", "UK")
    assert rows[0]["title"] == "Cook" and "what=cook" in calls[0][1]
    assert boards.fetch_board("adzuna", http, "cook", "", "ZZ") == []


def test_term_filter_on_feeds_that_ignore_terms():
    http, calls = make({"remoteok.com/api": [{"legal": "x"},
                                            {"position": "Customer Support Agent", "company": "A", "url": "u1"},
                                            {"position": "Backend Engineer", "company": "B", "url": "u2"}]})
    rows = boards.fetch_board("remoteok", http, "customer support")
    assert [r["title"] for r in rows] == ["Customer Support Agent"]
    boards.fetch_board("remoteok", http, "engineer")
    assert len(calls) == 1  # second term served from the run cache


def test_fetch_nhs_himalayas_jobicy():
    http, calls = make({"jobs.nhs.uk/api/v1/search_xml": fixture("nhs.xml"),
                        "himalayas.app/jobs/api/search": {"jobs": [{"title": "Nurse", "guid": "g1"}]},
                        "jobicy.com/api/v2/remote-jobs": {"jobs": [{"jobTitle": "Nurse", "url": "j1"}]}})
    assert boards.fetch_board("nhsjobs", http, "support worker", "Exampleton")[0]["company"] == "Example NHS Trust"
    assert boards.fetch_board("himalayas", http, "nurse")[0]["title"] == "Nurse"
    assert boards.fetch_board("jobicy", http, "nurse")[0]["title"] == "Nurse"
    assert "tag=nurse" in calls[-1][1]
    with pytest.raises(ValueError):
        boards.fetch_board("nope", http)


def test_remote_country_only_when_single():
    assert boards.one_country("USA, Canada") is None and boards.one_country("Canada only") == "CA"
    rows = boards.parse_remotive({"jobs": [{"title": "x", "candidate_required_location": "USA, Canada"}]})
    assert rows[0]["country"] is None


def test_jobbank_keeps_the_persons_province():
    assert boards.province_of("Vancouver, BC") == "BC" and boards.province_of("Halifax, Nova Scotia") == "NS"
    assert boards.province_of("Vancouver") is None
    html = fixture("jobbank.html") + fixture("jobbank.html").replace("Surrey (BC)", "Laval (QC)").replace("41000001", "41000002")
    http, _ = make({"jobbank.gc.ca/jobsearch/jobsearch": html})
    assert [r["location"] for r in boards.fetch_board("jobbank", http, "forklift", "Surrey, BC")] == ["Surrey (BC)"]
    assert len(boards.fetch_board("jobbank", http, "forklift", "Surrey")) == 2
