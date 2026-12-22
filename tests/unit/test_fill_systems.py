"""Routing by form system (callback/fill/systems.py) and the Job Bank stager (callback/fill/jobbank.py).
Synthetic postings only."""
from pathlib import Path

import pytest

from conftest import free_port
from callback import build
from callback.fill import jobbank, systems

FIX = Path(__file__).parent / "fixtures" / "jobbank"
NOSLEEP = lambda s: None  # noqa: E731


@pytest.mark.parametrize("url,route,system", [
    ("https://apply.workable.com/example-co/j/ABC123/", "apply_sheet", "workable"),
    ("https://example.applytojob.com/apply/xyz/Role", "apply_sheet", "jazzhr"),
    ("https://recruiting.paylocity.com/recruiting/jobs/Details/1/Example", "apply_sheet", "paylocity"),
    ("https://ats.rippling.com/example/jobs/1", "apply_sheet", "rippling"),
    ("https://example.hrmdirect.com/employment/job-opening.php?req=1", "apply_sheet", "clearcompany"),
    ("https://jobs.lever.co/example/abc", "your_chrome", "lever"),
    ("https://boards.greenhouse.io/example/jobs/1", "tabs", "greenhouse"),
    ("https://jobs.ashbyhq.com/example/1", "tabs", "ashby"),
    ("https://example.wd5.myworkdayjobs.com/en-US/Careers/job/X_R1", "tabs", "workday"),
    ("https://www.jobbank.gc.ca/jobsearch/jobposting/12345", "jobbank", "jobbank"),
    ("https://jobs.dayforcehcm.com/en-US/example/CANDIDATEPORTAL/jobs/9", "by_hand", "dayforce"),
    ("https://careers.example.com/jobs/7", "tabs", "unknown"),
])
def test_route_by_url(url, route, system):
    r = systems.route_for({"url": url})
    assert (r["route"], r["system"]) == (route, system) and r["why"]


def test_route_by_page_markers():
    page = '<html><div class="cf-turnstile" data-sitekey="x"></div></html>'
    r = systems.route_for({"url": "https://careers.example.com/apply/1"}, page)
    assert r["route"] == "apply_sheet" and "Turnstile" in r["why"]
    r = systems.route_for({"url": "https://careers.example.com/apply/1"}, '<iframe src="https://apply.workable.com/x"></iframe>')
    assert r["system"] == "workable" and r["route"] == "apply_sheet"
    r = systems.route_for({"url": "https://careers.example.com/apply/1"}, '<script src="https://hcaptcha.com/1/api.js"></script>')
    assert r["route"] == "your_chrome"


def test_non_online_keeps_its_route_and_split():
    assert systems.route_for({"url": "mailto:jobs@example.com"})["route"] == "email"
    tabs, other = systems.split([{"id": "1", "url": "https://boards.greenhouse.io/x/jobs/1"},
                                 {"id": "2", "url": "https://jobs.lever.co/x/1"}])
    assert [t["id"] for t in tabs] == ["1"] and other[0][1]["route"] == "your_chrome"
    assert "your regular Chrome" in systems.say(other[0][1])


def test_parse_howto_skips_jobbank_and_social():
    h = jobbank.parse_howto((FIX / "howto.html").read_text())
    assert h["emails"] == ["hiring@example.org"]
    assert h["links"] == ["https://careers.example.org/jobs/42"]


def test_pacer_never_under_twenty_seconds():
    t = [0.0]
    slept = []
    p = jobbank.Pacer(gap=5, jitter=8, clock=lambda: t[0], sleep=lambda s: slept.append(s) or t.__setitem__(0, t[0] + s),
                      rand=lambda: 0.5)
    p.wait()
    p.wait()
    t[0] += 3
    p.wait()
    assert slept[0] == pytest.approx(24.0) and slept[1] == pytest.approx(21.0)
    assert jobbank.is_blocked((FIX / "waf.html").read_text())
    assert jobbank.direct_apply_url("https://www.jobbank.gc.ca/jobsearch/jobposting/123?source=x") == \
        "https://www.jobbank.gc.ca/jobsearch/directapply/123"


class FakeTab:
    target_id = "T"

    def __init__(self, pages):
        self.pages, self.url = pages, None
        self.loads = []

    def goto(self, url, wait=0):
        self.loads.append(url)
        self.url = url

    def eval(self, js):
        p = self.pages.get(self.url) or {}
        return p if "HOWTO" not in js else p

    def describe(self, sel):
        return None


def test_stage_stops_at_firewall_and_maps_email():
    pages = {"https://www.jobbank.gc.ca/jobsearch/jobposting/1": {"text": "Email hiring@example.org", "links": [], "direct": False, "page": "ok"},
             "https://www.jobbank.gc.ca/jobsearch/jobposting/2": {"text": "", "links": [], "direct": False, "page": "Web Application Firewall"},
             "https://www.jobbank.gc.ca/jobsearch/jobposting/3": {"text": "x", "links": [], "direct": False, "page": "ok"}}
    tab = FakeTab(pages)
    items = [{"id": str(i), "url": f"https://www.jobbank.gc.ca/jobsearch/jobposting/{i}"} for i in (1, 2, 3)]
    res = jobbank.stage(tab, items, {}, jobbank.Pacer(sleep=NOSLEEP), sleep=NOSLEEP)
    assert res[0]["apply_route"] == "mailto:hiring@example.org" and "fill kit 1" in res[0]["reasons"][0]
    assert res[1]["verdict"] == "Blocked" and len(res) == 2  # the third posting is never loaded
    assert not any(u.endswith("/3") for u in tab.loads)


def test_stage_one_direct_apply_at_a_time():
    pages = {f"https://www.jobbank.gc.ca/jobsearch/jobposting/{i}": {"text": "", "links": [], "direct": True, "page": "ok"} for i in (1, 2)}
    tab = FakeTab(pages)
    tab.eval = lambda js: (pages.get(tab.url) or {"page": "ok"}) if "HOWTO" in js or "howtoapply" in js else "ok"
    filled = []
    res = jobbank.stage(tab, [{"id": "1", "url": "https://www.jobbank.gc.ca/jobsearch/jobposting/1"},
                              {"id": "2", "url": "https://www.jobbank.gc.ca/jobsearch/jobposting/2"}], {},
                        jobbank.Pacer(sleep=NOSLEEP), sleep=NOSLEEP,
                        fill_tab=lambda t, it, a: filled.append(it["apply_url"]) or {"verdict": "Just Submit", "reasons": []})
    assert filled == ["https://www.jobbank.gc.ca/jobsearch/directapply/1"]
    assert res[0]["verdict"] == "Needs you" and "share my email" in res[0]["reasons"][-1]
    assert res[1]["verdict"] == "Waiting"


@pytest.mark.skipif(not build.find_chrome(), reason="needs Chrome")
def test_show_how_to_apply_in_a_browser(tmp_path):
    from callback import fill
    from callback.fill.cdp import Browser
    port = free_port()
    proc = fill.launch(port, tmp_path / "p", headless=True)
    b = None
    try:
        b = Browser(port)
        tab = b.new_tab("about:blank")
        tab.goto((FIX / "howto.html").resolve().as_uri())
        jobbank._show_howto(tab, NOSLEEP)
        info = tab.eval(jobbank.HOWTO_JS)
        assert jobbank.parse_howto(info["text"], info["links"])["emails"] == ["hiring@example.org"]
    finally:
        if b:
            b.close()
        if proc:
            proc.terminate()


def test_cli_route_table(me, capsys):
    import argparse
    from callback.fill import cli
    p = argparse.ArgumentParser()
    cli.add_arguments(p)
    a = p.parse_args(["route", "--url", "https://jobs.lever.co/example/abc"])
    assert cli.main(a, out=print) == 0
    assert "your_chrome (lever)" in capsys.readouterr().out
