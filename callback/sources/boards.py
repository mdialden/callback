"""Public job boards: remote boards (JSON and RSS) and government job banks. Read-only, no login.

USAJOBS needs a free API key (USAJOBS_API_KEY and USAJOBS_EMAIL in the environment); without it the
adapter reports "needs a key" and is skipped. Job Bank (Canada) and Find a Job (UK) are read from
their public search pages at the slow government pace (20 seconds between pages).
"""
from __future__ import annotations

import os
import re
import xml.etree.ElementTree as ET

from .base import iso_date, make_row, strip_html


# ---------------------------------------------------------------- remote boards

def parse_remotive(data: dict) -> list[dict]:
    return [make_row("remotive", company=j.get("company_name", ""), title=j.get("title", ""),
                     location=j.get("candidate_required_location") or "Remote", url=j.get("url", ""),
                     posted_at=j.get("publication_date"), description=j.get("description") or "", ats="remotive",
                     remote=True, pay=j.get("salary") or None, req_id=j.get("id"))
            for j in data.get("jobs", [])]


def parse_remoteok(data: list) -> list[dict]:
    out = []
    for j in data or []:
        if not isinstance(j, dict) or not j.get("position"):
            continue
        pay = None
        if j.get("salary_min") and j.get("salary_max"):
            pay = f"USD {j['salary_min']}-{j['salary_max']}"
        out.append(make_row("remoteok", company=j.get("company", ""), title=j.get("position", ""),
                            location=j.get("location") or "Remote", url=j.get("url") or j.get("apply_url") or "",
                            apply_url=j.get("apply_url"), posted_at=j.get("date"), description=j.get("description") or "",
                            ats="remoteok", remote=True, pay=pay, req_id=j.get("id")))
    return out


def parse_rss(xml_text: str, source: str) -> list[dict]:
    root = ET.fromstring(xml_text.encode("utf-8"))
    out = []
    for it in root.iter("item"):
        title = it.findtext("title") or ""
        company = ""
        m = re.match(r"^\s*([^:]{2,80}):\s*(.+)$", title)  # "Company: Title" (We Work Remotely)
        if m:
            company, title = m.group(1).strip(), m.group(2).strip()
        out.append(make_row(source, company=company, title=title, location=it.findtext("region") or "Remote",
                            url=it.findtext("link") or "", posted_at=it.findtext("pubDate"),
                            description=it.findtext("description") or "", ats=source, remote=True,
                            req_id=it.findtext("guid")))
    return out


def parse_arbeitnow(data: dict) -> list[dict]:
    return [make_row("arbeitnow", company=j.get("company_name", ""), title=j.get("title", ""),
                     location=j.get("location") or "", url=j.get("url", ""), posted_at=j.get("created_at"),
                     description=j.get("description") or "", ats="arbeitnow", remote=bool(j.get("remote")),
                     req_id=j.get("slug"))
            for j in data.get("data", [])]


# ---------------------------------------------------------------- government job banks

def parse_jobbank(html: str) -> list[dict]:
    out = []
    for jid, body in re.findall(r'<article[^>]*id="article-(\d+)"[^>]*>(.*?)</article>', html, re.S):
        def grab(pat):
            m = re.search(pat, body, re.S)
            return re.sub(r"\s+", " ", strip_html(m.group(1))).strip() if m else ""
        title = grab(r'<span class="noctitle"[^>]*>(.*?)</span>')
        company = grab(r'<li class="business"[^>]*>(.*?)</li>')
        loc = grab(r'<li class="location"[^>]*>(.*?)</li>').replace("Location", "").strip()
        pay = grab(r'<li class="salary"[^>]*>(.*?)</li>').replace("Salary", "").strip()
        posted = iso_date(grab(r'<li class="date"[^>]*>(.*?)</li>'))
        out.append(make_row("jobbank", company=company, title=title, location=loc,
                            url=f"https://www.jobbank.gc.ca/jobsearch/jobposting/{jid}", posted_at=posted, ats="jobbank",
                            country="CA", req_id=jid, pay=pay or None,
                            direct_apply=("Direct Apply" in body or "directapply" in body.lower())))
    return out


def parse_findajob(html: str) -> list[dict]:
    out = []
    for body in re.findall(r'<div class="search-result"[^>]*>(.*?)</div>\s*(?=<div class="search-result"|</div>|$)', html, re.S):
        m = re.search(r'<h3[^>]*>\s*<a[^>]*href="([^"]+)"[^>]*>(.*?)</a>', body, re.S)
        if not m:
            continue
        url, title = m.group(1), strip_html(m.group(2))
        lis = [strip_html(x) for x in re.findall(r"<li[^>]*>(.*?)</li>", body, re.S)]
        date = next((iso_date(x) for x in lis if iso_date(x)), None)
        comp_loc = next((x for x in lis if " - " in x), "")
        company, _, loc = comp_loc.partition(" - ")
        pay = next((x for x in lis if "£" in x), None)
        jid = re.search(r"/details/(\d+)", url)
        out.append(make_row("findajob", company=company.strip(), title=title, location=loc.strip(), url=url,
                            posted_at=date, ats="findajob", country="GB", req_id=jid.group(1) if jid else None, pay=pay))
    return out


def parse_usajobs(data: dict) -> list[dict]:
    out = []
    for item in ((data.get("SearchResult") or {}).get("SearchResultItems") or []):
        d = item.get("MatchedObjectDescriptor") or {}
        pay = None
        rem = d.get("PositionRemuneration") or []
        if rem:
            pay = f"USD {rem[0].get('MinimumRange')}-{rem[0].get('MaximumRange')} {rem[0].get('Description', '')}".strip()
        out.append(make_row("usajobs", company=d.get("OrganizationName", ""), title=d.get("PositionTitle", ""),
                            location=d.get("PositionLocationDisplay", ""), url=d.get("PositionURI", ""),
                            apply_url=(d.get("ApplyURI") or [None])[0], posted_at=d.get("PublicationStartDate"),
                            description=((d.get("UserArea") or {}).get("Details") or {}).get("JobSummary", ""),
                            ats="usajobs", country="US", req_id=d.get("PositionID"), pay=pay,
                            closes_at=iso_date(d.get("ApplicationCloseDate"))))
    return out


# ---------------------------------------------------------------- fetchers

def fetch_board(name: str, http, term: str = "", place: str = "") -> list[dict]:
    if name == "remotive":
        return parse_remotive(http.get_json("https://remotive.com/api/remote-jobs", params={"search": term, "limit": 100}))
    if name == "remoteok":
        rows = parse_remoteok(http.get_json("https://remoteok.com/api"))
        return [r for r in rows if not term or term.lower() in (r["title"] + " " + r["description"]).lower()]
    if name == "weworkremotely":
        return parse_rss(http.get("https://weworkremotely.com/remote-jobs.rss", check_bot=False).text, "weworkremotely")
    if name == "arbeitnow":
        return parse_arbeitnow(http.get_json("https://www.arbeitnow.com/api/job-board-api"))
    if name == "jobbank":
        params = {"searchstring": term, "sort": "D"}
        if place:
            params["locationstring"] = place
        return parse_jobbank(http.get("https://www.jobbank.gc.ca/jobsearch/jobsearch", params=params).text)
    if name == "findajob":
        return parse_findajob(http.get("https://findajob.dwp.gov.uk/search", params={"q": term, "w": place}).text)
    if name == "usajobs":
        key, email = os.environ.get("USAJOBS_API_KEY"), os.environ.get("USAJOBS_EMAIL")
        if not key or not email:
            raise NeedsKey("USAJOBS needs a free key: set USAJOBS_API_KEY and USAJOBS_EMAIL (developer.usajobs.gov)")
        params = {"Keyword": term, "ResultsPerPage": 100}
        if place:
            params["LocationName"] = place
        return parse_usajobs(http.get_json("https://data.usajobs.gov/api/search", params=params,
                                           headers={"Host": "data.usajobs.gov", "User-Agent": email, "Authorization-Key": key,
                                                    "Accept": "application/json"}))
    raise ValueError(f"unknown board: {name}")


class NeedsKey(Exception):
    pass


BOARDS = ("remotive", "remoteok", "weworkremotely", "arbeitnow", "jobbank", "findajob", "usajobs")
BOARD_COUNTRY = {"jobbank": "CA", "findajob": "GB", "usajobs": "US"}
