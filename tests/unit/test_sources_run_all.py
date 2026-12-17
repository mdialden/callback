from _fakehttp import fixture, make
from callback.sources import run_all

CFG = {
    "families": [{"name": "cook", "titles": ["line cook", "cook"], "exclude": ["head"]}],
    "places": [{"label": "Leeds", "center": "Leeds", "country": "UK"}],
    "window_days": 30,
    "channels": {
        "remote_boards": ["remotive"],
        "government_banks": ["findajob", "usajobs", "jobbank"],
        "general_boards": ["Seek"],
        "employer_sites": [{"employer": "Diner", "url": "https://diner.example/careers"},
                           {"employer": "Grill", "ats": "lever", "slug": "grill"}],
        "unions_and_dispatch": ["https://hall.example/dispatch", "the local union hall"],
        "agencies": [{"employer": "Shy Staffing", "url": "https://shy.example/jobs"}],
        "newcomer_services": [{"name": "Welcome Centre", "url": "https://welcome.example"}],
    },
    "deny_sources": ["jobbank"],
}


def routes():
    return {
        "remotive.com/api/remote-jobs": {"jobs": [{"company_name": "Cloud Kitchen", "title": "Line Cook (Remote Ops)", "url": "r1",
                                                   "publication_date": "2026-12-15T00:00:00"},
                                                  {"company_name": "X", "title": "Head Cook", "url": "r2"},
                                                  {"company_name": "Y", "title": "Engineer", "url": "r3"}]},
        "findajob.dwp.gov.uk/search": (500, "down"),
        "https://diner.example/careers": fixture("careers_links.html"),
        "api.lever.co/v0/postings/grill": [{"text": "Grill Cook", "hostedUrl": "https://jobs.lever.co/grill/1",
                                            "descriptionPlain": "Flip burgers"}],
        "https://hall.example/dispatch": fixture("dispatch_feed.html"),
        "https://hall.example/dispatch.rss": fixture("dispatch.rss"),
        "https://shy.example/jobs": (403, "no"),
    }


def test_run_all_wide_net(monkeypatch, tmp_path):
    monkeypatch.delenv("USAJOBS_API_KEY", raising=False)
    http, calls = make(routes())
    (tmp_path / "p.txt").write_text("Title: Prep Cook\nCompany: Cafe\n\nChop.")
    rows, rep = run_all(CFG, http, pasted_dir=tmp_path, max_terms=2, details_cap=0)
    assert rep["pasted"]["kept"] == 1
    assert rep["remotive"]["found"] == 6 and rep["remotive"]["kept"] == 2  # two terms, Head Cook excluded
    assert rep["findajob"]["status"] == "error"
    assert rep["usajobs"]["found"] == 0  # a US bank is not asked about Leeds
    assert "jobbank" not in rep
    assert rep["Seek"]["status"] == "by hand"
    assert rep["site:Diner"]["kept"] == 1  # Line Cook; Dishwasher filtered out by title
    assert rep["lever:Grill"]["kept"] == 1
    assert rep["site:https://hall.example/dispatch"]["found"] == 1
    assert rep["site:https://hall.example/dispatch"]["kept"] == 0  # wireman is not a cook
    assert rep["the local union hall"]["status"] == "by hand"
    assert rep["site:Shy Staffing"]["status"] == "blocked"
    assert rep["Welcome Centre"]["note"] == "https://welcome.example"
    titles = sorted(r["title"] for r in rows)
    assert "Grill Cook" in titles and "Line Cook" in titles and "Prep Cook" in titles
    assert all(r.get("family") == "cook" for r in rows if r["source"] != "pasted")
    assert not any("jobbank" in c[1] for c in calls)


def test_usajobs_out_of_country_is_skipped():
    http, calls = make(routes())
    rows, rep = run_all({"families": CFG["families"], "places": CFG["places"],
                         "channels": {"government_banks": ["usajobs"]}}, http, details_cap=0)
    assert rep["usajobs"]["found"] == 0 and not calls


def test_only_and_details_enrichment():
    http, calls = make({"https://diner.example/careers": fixture("careers_links.html"),
                        "https://diner.example/careers/line-cook-123":
                            '<script type="application/ld+json">{"@type":"JobPosting","title":"Line Cook",'
                            '"description":"Grill and fry","datePosted":"2026-12-14"}</script>'})
    cfg = dict(CFG, channels={"employer_sites": [{"employer": "Diner", "url": "https://diner.example/careers"}],
                              "remote_boards": ["remotive"]})
    rows, rep = run_all(cfg, http, only=["site"], details_cap=5)
    assert list(rep) == ["site:Diner"]
    assert rows[0]["description"] == "Grill and fry" and rows[0]["posted_at"] == "2026-12-14"


def test_employers_csv(tmp_path):
    csvp = tmp_path / "employers.csv"
    csvp.write_text("company,ats,slug\nGrill,lever,grill\nOld,stale-lever,old\n")
    http, _ = make(routes())
    rows, rep = run_all({"families": CFG["families"], "employers_csv": str(csvp)}, http, details_cap=0)
    assert list(rep) == ["lever:Grill"] and rows[0]["title"] == "Grill Cook"
