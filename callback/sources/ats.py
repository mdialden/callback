"""Employer job boards read through their ATS's public JSON or RSS feeds. No login, no applying.

Each family has parse_<ats>(data, company) (pure, tested on fixtures) and board(ats, slug, company, http)
which fetches and parses. Slugs come from search.yaml `channels.employer_sites` or from detect.py.
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone

from .base import iso_date, make_row, strip_html


def parse_greenhouse(data: dict, company: str) -> list[dict]:
    out = []
    for j in data.get("jobs", []):
        out.append(make_row("greenhouse", company=company, title=j.get("title", ""),
                            location=(j.get("location") or {}).get("name") or "", url=j.get("absolute_url", ""),
                            posted_at=j.get("first_published") or j.get("updated_at"),
                            description=strip_html(j.get("content") or ""), ats="greenhouse",
                            req_id=j.get("requisition_id") or j.get("id")))
    return out


def parse_lever(data: list, company: str) -> list[dict]:
    out = []
    for j in data or []:
        cats = j.get("categories") or {}
        loc = cats.get("location") or ", ".join(cats.get("allLocations") or [])
        desc = j.get("descriptionPlain") or strip_html(j.get("description") or "")
        for lst in j.get("lists") or []:
            desc += "\n" + (lst.get("text") or "") + "\n" + strip_html(lst.get("content") or "")
        wp = (j.get("workplaceType") or "").lower()
        out.append(make_row("lever", company=company, title=j.get("text", ""), location=loc,
                            url=j.get("hostedUrl", ""), apply_url=j.get("applyUrl"), posted_at=j.get("createdAt"),
                            description=desc, ats="lever", remote=True if wp == "remote" else None,
                            country=j.get("country"), req_id=j.get("id")))
    return out


def parse_ashby(data: dict, company: str) -> list[dict]:
    out = []
    for j in data.get("jobs", []):
        if j.get("isListed") is False:
            continue
        country = (((j.get("address") or {}).get("postalAddress") or {}).get("addressCountry")) or None
        comp = (j.get("compensation") or {}).get("compensationTierSummary")
        out.append(make_row("ashby", company=company, title=j.get("title", ""), location=j.get("location") or "",
                            url=j.get("jobUrl", ""), apply_url=j.get("applyUrl"), posted_at=j.get("publishedAt"),
                            description=j.get("descriptionPlain") or j.get("descriptionHtml") or "", ats="ashby",
                            remote=bool(j.get("isRemote")) if j.get("isRemote") is not None else None,
                            country=country, req_id=j.get("id"), pay=comp))
    return out


def parse_workable(data: dict, slug: str, company: str) -> list[dict]:
    out = []
    for j in data.get("jobs", []):
        locs = j.get("locations") or [{"city": j.get("city"), "region": j.get("state"), "country": j.get("country"),
                                       "countryCode": j.get("country_code") or ""}]
        loc_txt = "; ".join(", ".join(x for x in [l.get("city"), l.get("region"), l.get("country")] if x) for l in locs)
        url = j.get("url") or j.get("shortlink") or f"https://apply.workable.com/{slug}/j/{j.get('shortcode')}/"
        out.append(make_row("workable", company=data.get("name") or company, title=j.get("title", ""), location=loc_txt,
                            url=url, apply_url=j.get("application_url") or url,
                            posted_at=j.get("published_on") or j.get("created_at"), description=j.get("description") or "",
                            ats="workable", remote=bool(j.get("telecommuting")) if j.get("telecommuting") is not None else None,
                            country=(locs[0].get("countryCode") if locs else None), req_id=j.get("shortcode")))
    return out


def parse_smartrecruiters(data: dict, slug: str, company: str) -> list[dict]:
    out = []
    for p in data.get("content", []):
        loc = p.get("location") or {}
        loc_txt = loc.get("fullLocation") or ", ".join(x for x in [loc.get("city"), loc.get("region"), (loc.get("country") or "").upper()] if x)
        out.append(make_row("smartrecruiters", company=(p.get("company") or {}).get("name") or company,
                            title=p.get("name", ""), location=loc_txt,
                            url=f"https://jobs.smartrecruiters.com/{slug}/{p.get('id')}", posted_at=p.get("releasedDate"),
                            ats="smartrecruiters", remote=bool(loc.get("remote")) if loc.get("remote") is not None else None,
                            country=loc.get("country"), req_id=p.get("refNumber") or p.get("id")))
    return out


def parse_recruitee(data: dict, company: str) -> list[dict]:
    out = []
    for o in data.get("offers", []):
        out.append(make_row("recruitee", company=o.get("company_name") or company, title=o.get("title", ""),
                            location=o.get("location") or ", ".join(x for x in [o.get("city"), o.get("state_name"), o.get("country")] if x),
                            url=o.get("careers_url", ""), apply_url=o.get("careers_apply_url"), posted_at=o.get("published_at"),
                            description=(o.get("description") or "") + "\n" + (o.get("requirements") or ""), ats="recruitee",
                            remote=bool(o.get("remote")) if o.get("remote") is not None else None,
                            country=o.get("country_code"), req_id=o.get("id")))
    return out


def parse_teamtailor(xml_text: str, company: str) -> list[dict]:
    tt = "{https://teamtailor.com/locations}"
    root = ET.fromstring(xml_text.encode("utf-8"))
    chan = root.find("channel")
    company = (chan.findtext("title") if chan is not None else None) or company
    out = []
    for it in root.iter("item"):
        names, cc = [], None
        for l in it.findall(f"{tt}locations/{tt}location"):
            names.append(l.findtext(f"{tt}name") or ", ".join(x for x in [l.findtext(f"{tt}city"), l.findtext(f"{tt}country")] if x))
            cc = cc or l.findtext(f"{tt}country")
        rs = (it.findtext("remoteStatus") or "").lower()
        out.append(make_row("teamtailor", company=company, title=it.findtext("title") or "",
                            location="; ".join(n for n in names if n), url=it.findtext("link") or "",
                            posted_at=it.findtext("pubDate"), description=it.findtext("description") or "", ats="teamtailor",
                            remote=True if rs in ("fully", "remote") else None, country=cc, req_id=it.findtext("guid")))
    return out


def parse_bamboohr(data: dict, slug: str, company: str) -> list[dict]:
    out = []
    for j in data.get("result", []):
        loc = j.get("location") or {}
        aloc = j.get("atsLocation") or {}
        loc_txt = ", ".join(x for x in [loc.get("city") or aloc.get("city"), loc.get("state") or aloc.get("state"), aloc.get("country")] if x)
        if j.get("isRemote") and "remote" not in loc_txt.lower():
            loc_txt = (loc_txt + " (Remote)").strip()
        out.append(make_row("bamboohr", company=company, title=j.get("jobOpeningName", ""), location=loc_txt,
                            url=f"https://{slug}.bamboohr.com/careers/{j.get('id')}", ats="bamboohr",
                            remote=bool(j.get("isRemote")) if j.get("isRemote") is not None else None,
                            country=aloc.get("country"), req_id=j.get("id")))
    return out


def workday_posted(txt: str | None, now: datetime | None = None) -> str | None:
    if not txt:
        return None
    now = now or datetime.now(timezone.utc)
    t = txt.lower()
    if "today" in t:
        return now.strftime("%Y-%m-%d")
    if "yesterday" in t:
        return (now - timedelta(days=1)).strftime("%Y-%m-%d")
    m = re.search(r"(\d+)\+?\s+days?", t)
    return (now - timedelta(days=int(m.group(1)))).strftime("%Y-%m-%d") if m else None


def parse_workday(data: dict, tenant: str, wd: str, site: str, company: str) -> list[dict]:
    base = f"https://{tenant}.{wd}.myworkdayjobs.com"
    out = []
    for p in data.get("jobPostings") or []:
        url = f"{base}/{site}{p.get('externalPath') or ''}"
        out.append(make_row("workday", company=company, title=p.get("title", ""), location=p.get("locationsText", ""),
                            url=url, apply_url=url + "/apply", posted_at=workday_posted(p.get("postedOn")), ats="workday",
                            remote=True if (p.get("remoteType") or "").lower().startswith("remote") else None,
                            req_id=(p.get("bulletFields") or [None])[0]))
    return out


FAMILIES = ("greenhouse", "lever", "ashby", "workable", "smartrecruiters", "recruitee", "teamtailor", "bamboohr", "workday")


def board(ats: str, slug: str, company: str, http, text: str = "") -> list[dict]:
    """Fetch one employer's open roles. Raises http.Blocked when the site refuses."""
    company = company or slug
    if ats == "greenhouse":
        return parse_greenhouse(http.get_json(f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true"), company)
    if ats == "lever":
        return parse_lever(http.get_json(f"https://api.lever.co/v0/postings/{slug}?mode=json"), company)
    if ats == "ashby":
        return parse_ashby(http.get_json(f"https://api.ashbyhq.com/posting-api/job-board/{slug}?includeCompensation=true"), company)
    if ats == "workable":
        return parse_workable(http.get_json(f"https://apply.workable.com/api/v1/widget/accounts/{slug}?details=true"), slug, company)
    if ats == "smartrecruiters":
        return parse_smartrecruiters(http.get_json(f"https://api.smartrecruiters.com/v1/companies/{slug}/postings?limit=100"), slug, company)
    if ats == "recruitee":
        return parse_recruitee(http.get_json(f"https://{slug}.recruitee.com/api/offers/"), company)
    if ats == "teamtailor":
        return parse_teamtailor(http.get(f"https://{slug}.teamtailor.com/jobs.rss", check_bot=False).text, company)
    if ats == "bamboohr":
        return parse_bamboohr(http.get_json(f"https://{slug}.bamboohr.com/careers/list"), slug, company)
    if ats == "workday":
        tenant, wd, site = slug.split("|")
        url = f"https://{tenant}.{wd}.myworkdayjobs.com/wday/cxs/{tenant}/{site}/jobs"
        rows, off = [], 0
        while off < 200:
            d = http.post_json(url, {"appliedFacets": {}, "limit": 20, "offset": off, "searchText": text})
            got = parse_workday(d, tenant, wd, site, company)
            rows += got
            off += 20
            if not got or off >= (d.get("total") or 0):
                break
        return rows
    raise ValueError(f"unknown ATS family: {ats}")
