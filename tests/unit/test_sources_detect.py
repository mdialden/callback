from _fakehttp import make
from callback.sources import detect

CASES = {
    "https://acme.wd5.myworkdayjobs.com/en-US/External/job/X": ("workday", "acme|wd5|External"),
    "https://wd3.myworkdaysite.com/recruiting/acme/Careers": ("workday", "acme|wd3|Careers"),
    "https://job-boards.greenhouse.io/acme": ("greenhouse", "acme"),
    "https://jobs.eu.lever.co/acme/1": ("lever", "acme"),
    "https://jobs.ashbyhq.com/Acme": ("ashby", "Acme"),
    "https://careers.smartrecruiters.com/Acme1": ("smartrecruiters", "Acme1"),
    "https://apply.workable.com/acme/": ("workable", "acme"),
    "https://acme.recruitee.com/o/x": ("recruitee", "acme"),
    "https://acme.teamtailor.com/jobs": ("teamtailor", "acme"),
    "https://acme.bamboohr.com/careers": ("bamboohr", "acme"),
    "https://acme.pinpointhq.com/": ("pinpoint", "acme"),
    "https://acme.breezy.hr/": ("breezy", "acme"),
    "https://acme.jobs.personio.de/": ("personio", "acme"),
    "https://acme.applytojob.com/apply": ("jazzhr", "acme"),
    "https://jobs.jobvite.com/acme/jobs": ("jobvite", "acme"),
    "https://careers-acme.icims.com/jobs/search": ("icims", "careers-acme"),
    "https://www.governmentjobs.com/careers/seattle": ("neogov", "seattle"),
    "https://bcpublicservice.hua.hrsmart.com/hr/ats/JobSearch/viewAll": ("hrsmart", "bcpublicservice"),
    "https://recruiting.ultipro.com/ACM1000/JobBoard/0f8fad5b-d9cb-469f-a165-70867728950e": (
        "ukg", "recruiting.ultipro.com|ACM1000|0f8fad5b-d9cb-469f-a165-70867728950e"),
    "https://acme.taleo.net/careersection": ("taleo", "acme"),
    "https://eabc.fa.us2.oraclecloud.com/hcmUI/CandidateExperience/en/sites/CX": ("oracle", "eabc.fa.us2.oraclecloud.com|CX"),
}


def test_patterns():
    for url, want in CASES.items():
        assert detect.detect_in_text(url) == want, url
    assert detect.ats_from_url("https://example.com/careers") == ""
    assert detect.detect_in_text("https://boards.greenhouse.io/embed/job_board/js") is None


def test_detect_from_page_and_link_hop():
    http, _ = make({
        "https://www.acme.example/careers": '<a href="/about">About</a><a href="https://jobs.lever.co/acme">Open roles</a>',
        "https://www.beta.example/careers": '<a href="/work-with-us">Work with us</a>',
        "https://www.beta.example/work-with-us": '<iframe src="https://boards.greenhouse.io/embed/job_board?for=beta"></iframe>',
        "https://www.gamma.example/": '<script src="https://assets.jibecdn.com/x.js"></script>',
    })
    d = detect.detect("", http, domain="acme.example")
    assert (d["ats"], d["slug"], d["from"]) == ("lever", "acme", "page")
    d = detect.detect("https://www.beta.example/careers", http)
    assert (d["ats"], d["slug"], d["from"]) == ("greenhouse", "beta", "link-page")
    d = detect.detect("https://www.gamma.example/", http)
    assert d["ats"] == "jibe" and d["slug"] == "www.gamma.example"


def test_detect_blocked_and_unknown():
    http, calls = make({"https://www.shy.example/careers": (403, "no"),
                        "https://www.plain.example/careers": "<p>Email us your resume.</p>"})
    assert detect.detect("https://www.shy.example/careers", http)["ats"] == "blocked"
    assert detect.detect("https://www.plain.example/careers", http)["ats"] == "unknown"
    assert detect.detect("https://www.plain.example/careers")["ats"] == "unknown"
