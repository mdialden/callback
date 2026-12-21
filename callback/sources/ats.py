"""Employer job boards read through their ATS's public JSON or RSS feeds. No login, no applying.

Each family has parse_<ats>(data, company) (pure, tested on fixtures) and board(ats, slug, company, http)
which fetches and parses. Slugs come from search.yaml `channels.employer_sites` or from detect.py.
"""
from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

from .base import infer_country, iso_date, make_row, strip_html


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


def parse_workday_detail(data: dict) -> str:
    info = data.get("jobPostingInfo") or {}
    return strip_html(info.get("jobDescription") or "")


def parse_smartrecruiters_detail(data: dict) -> str:
    secs = ((data.get("jobAd") or {}).get("sections") or {})
    parts = [(secs.get(k) or {}).get("text") or "" for k in ("companyDescription", "jobDescription", "qualifications",
                                                             "additionalInformation")]
    return strip_html("\n".join(p for p in parts if p))


def parse_pinpoint(data: dict, slug: str, company: str) -> list[dict]:
    out = []
    for j in data.get("data", []):
        loc = j.get("location") or {}
        loc_txt = loc.get("name") or ", ".join(x for x in [loc.get("city"), loc.get("province")] if x)
        wp = (j.get("workplace_type") or "").lower()
        desc = "\n".join(str(j.get(k) or "") for k in ("description", "key_responsibilities",
                                                       "skills_knowledge_expertise", "benefits"))
        url = j.get("url") or f"https://{slug}.pinpointhq.com/postings/{j.get('id')}"
        pay = None
        if j.get("compensation_minimum") and j.get("compensation_maximum"):
            pay = f"{j.get('compensation_currency') or ''} {j['compensation_minimum']}-{j['compensation_maximum']}".strip()
        out.append(make_row("pinpoint", company=company, title=j.get("title", ""), location=loc_txt, url=url,
                            posted_at=j.get("published_at") or j.get("created_at"), description=desc, ats="pinpoint",
                            remote=True if wp == "remote" else (False if wp == "onsite" else None),
                            req_id=j.get("id"), pay=pay))
    return out


def parse_breezy(data: list, company: str) -> list[dict]:
    out = []
    for j in data if isinstance(data, list) else []:
        loc = j.get("location") or {}
        cc = ((loc.get("country") or {}).get("id") or "").upper() or None
        out.append(make_row("breezy", company=(j.get("company") or {}).get("name") or company, title=j.get("name", ""),
                            location=loc.get("name") or "", url=j.get("url", ""), posted_at=j.get("published_date"),
                            description=j.get("description") or "", ats="breezy",
                            remote=bool(loc.get("is_remote")) if loc.get("is_remote") is not None else None,
                            country=cc, req_id=j.get("id"),
                            employment_type=(j.get("type") or {}).get("name") if isinstance(j.get("type"), dict) else None))
    return out


def parse_personio(xml_text: str, slug: str, company: str) -> list[dict]:
    root = ET.fromstring(xml_text.encode("utf-8"))
    out = []
    for p in root.iter("position"):
        jid = p.findtext("id") or ""
        desc = []
        for jd in p.iter("jobDescription"):
            desc.append((jd.findtext("name") or "") + "\n" + strip_html(jd.findtext("value") or ""))
        offices = [p.findtext("office") or ""] + [o.text or "" for o in p.findall("additionalOffices/office")]
        out.append(make_row("personio", company=p.findtext("subcompany") or company, title=p.findtext("name") or "",
                            location="; ".join(o for o in offices if o), url=f"https://{slug}.jobs.personio.de/job/{jid}",
                            posted_at=p.findtext("createdAt"), description="\n".join(desc), ats="personio", req_id=jid,
                            employment_type=" ".join(x for x in [p.findtext("employmentType"), p.findtext("schedule")] if x) or None))
    return out


def parse_jibe(data: dict, host: str, company: str) -> list[dict]:
    out = []
    for item in data.get("jobs", []):
        j = item.get("data") or item
        url = (j.get("meta_data") or {}).get("canonical_url") or f"https://{host}/jobs/{j.get('slug')}"
        loc = ", ".join(x for x in [j.get("city") or j.get("location_name"), j.get("state")] if x) or j.get("full_location", "")
        desc = "\n".join(x for x in [j.get("description"), j.get("qualifications"), j.get("responsibilities")] if x)
        out.append(make_row("jibe", company=j.get("hiring_organization") or company, title=j.get("title", ""), location=loc,
                            url=url, apply_url=j.get("apply_url") or url, posted_at=j.get("posted_date"),
                            description=desc, ats="icims", country=(j.get("country_code") or "") or None,
                            req_id=j.get("req_id") or j.get("slug"),
                            employment_type=(j.get("tags1") or [None])[0] if isinstance(j.get("tags1"), list) else None))
    return out


ULTI_CC = {"CAN": "CA", "USA": "US", "GBR": "GB", "AUS": "AU"}


def ultipro_payload(skip: int, top: int = 50, query: str = "") -> dict:
    return {"opportunitySearch": {"Top": top, "Skip": skip, "QueryString": query,
                                  "OrderBy": [{"Value": "postedDateDesc", "PropertyName": "PostedDate", "Ascending": False}],
                                  "Filters": []},
            "matchCriteria": {"PreferredJobs": [], "Educations": [], "LicenseAndCertifications": [], "Skills": [],
                              "hasNoLicenses": False, "SkippedSkills": []}}


def parse_ultipro(data: dict, host: str, tenant: str, guid: str, company: str) -> list[dict]:
    out = []
    for o in data.get("opportunities", []):
        locs, cc = [], None
        for l in o.get("Locations") or []:
            a = l.get("Address") or {}
            parts = [a.get("City"), (a.get("State") or {}).get("Code"), (a.get("Country") or {}).get("Code")]
            locs.append(", ".join(p for p in parts if p) or l.get("LocalizedName") or "")
            cc = cc or ULTI_CC.get((a.get("Country") or {}).get("Code") or "")
        url = f"https://{host}/{tenant}/JobBoard/{guid}/OpportunityDetail?opportunityId={o.get('Id')}"
        out.append(make_row("ukg", company=company, title=o.get("Title", ""), location="; ".join(locs), url=url,
                            posted_at=o.get("PostedDate"), description=o.get("BriefDescription") or "", ats="ukg",
                            country=cc, req_id=o.get("RequisitionNumber") or o.get("Id")))
    return out


ADP_BASE = "https://workforcenow.adp.com/mascsr/default/careercenter/public/events/staffing/v1/job-requisitions"


def parse_adp(data: dict, cid: str, company: str) -> list[dict]:
    out = []
    for j in data.get("jobRequisitions", []):
        locs, cc = [], None
        for l in j.get("requisitionLocations") or []:
            nm = ((l.get("nameCode") or {}).get("shortName") or "").strip()
            a = l.get("address") or {}
            locs.append(nm or ", ".join(x for x in [a.get("cityName"),
                                                     (a.get("countrySubdivisionLevel1") or {}).get("codeValue")] if x))
            cc = cc or (((a.get("country") or {}).get("codeValue") or "").upper() or None)
        url = (f"https://workforcenow.adp.com/mascsr/default/mdf/recruitment/recruitment.html"
               f"?cid={cid}&jobId={j.get('itemID')}&source=CC2")
        out.append(make_row("adp", company=company, title=j.get("requisitionTitle", ""),
                            location="; ".join(l for l in locs if l), url=url, posted_at=j.get("postDate"), ats="adp",
                            country=cc, req_id=j.get("clientRequisitionID") or j.get("itemID")))
    return out


def parse_oracle(data: dict, host: str, site: str, company: str) -> list[dict]:
    """Oracle Recruiting Cloud: the list its own public careers page loads."""
    out = []
    for item in data.get("items") or []:
        for j in item.get("requisitionList") or []:
            locs = [j.get("PrimaryLocation") or ""] + [x.get("Name") or "" for x in j.get("secondaryLocations") or []]
            wp = str(j.get("WorkplaceTypeCode") or "")
            out.append(make_row("oracle", company=company, title=j.get("Title", ""), location="; ".join(x for x in locs[:6] if x),
                                url=f"https://{host}/hcmUI/CandidateExperience/en/sites/{site}/job/{j.get('Id')}",
                                posted_at=j.get("PostedDate"), description=j.get("ShortDescriptionStr") or "", ats="oracle",
                                remote=True if wp == "ORA_REMOTE" else None, country=j.get("PrimaryLocationCountry"),
                                req_id=j.get("Id"), employment_type=j.get("JobSchedule")))
    return out


def parse_paylocity(html: str, company: str) -> list[dict]:
    """Paylocity: the page carries its own list of openings as data."""
    m = re.search(r"window\.pageData\s*=\s*(\{.*?\});?\s*(?:</script>|\n)", html, re.S)
    if not m:
        return []
    out = []
    for j in json.loads(m.group(1)).get("Jobs") or []:
        a = j.get("JobLocation") or {}
        loc = ", ".join(x for x in [a.get("City"), a.get("State")] if x) or j.get("LocationName") or ""
        out.append(make_row("paylocity", company=company, title=j.get("JobTitle", ""), location=loc,
                            url=f"https://recruiting.paylocity.com/Recruiting/Jobs/Details/{j.get('JobId')}",
                            posted_at=j.get("PublishedDate"), description=j.get("Description") or "", ats="paylocity",
                            remote=True if j.get("IsRemote") else None, country=ULTI_CC.get(a.get("Country") or ""), req_id=j.get("JobId")))
    return out


# --------------------------------------------------------------------------- registry

FAMILIES = ("greenhouse", "lever", "ashby", "workable", "smartrecruiters", "recruitee", "teamtailor", "bamboohr",
            "workday", "pinpoint", "breezy", "personio", "jibe", "ukg", "adp", "oracle", "paylocity",
            "jobvite", "icims", "neogov", "hrsmart", "jazzhr")
# Seen often, but there is no public feed a plain reader can use. The person checks these by hand.
BY_HAND = {
    "taleo": "Taleo boards need a browser session",
    "successfactors": "SuccessFactors boards need a browser session",
    "dayforce": "Dayforce portals refuse plain readers; check the board in a browser",
    "peoplesoft": "PeopleSoft boards need a browser session",
    "paycom": "Paycom boards need a browser session",
}
ALIASES = {"ultipro": "ukg", "jazz": "jazzhr", "governmentjobs": "neogov", "bcps": "hrsmart", "icims-attract": "jibe"}


def board(ats: str, slug: str, company: str, http, text: str = "") -> list[dict]:
    """Fetch one employer's open roles. Raises http.Blocked when the site refuses."""
    from . import ats_html
    ats = ALIASES.get(ats, ats)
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
        return parse_smartrecruiters(http.get_json(f"https://api.smartrecruiters.com/v1/companies/{slug}/postings",
                                                   params={"limit": 100, "q": text}), slug, company)
    if ats == "oracle":
        host, site = slug.split("|")
        rows, off = [], 0
        while off < (75 if text else 200):
            word = f',keyword="{text}"' if text else ""
            d = http.get_json(f"https://{host}/hcmRestApi/resources/latest/recruitingCEJobRequisitions?onlyData=true"
                              f"&expand=requisitionList.secondaryLocations&finder="
                              + quote(f"findReqs;siteNumber={site},limit=25,offset={off},sortBy=POSTING_DATES_DESC{word}", safe=";=,"))
            got = parse_oracle(d, host, site, company)
            rows += got
            off += 25
            if len(got) < 25 or off >= int(((d.get("items") or [{}])[0]).get("TotalJobsCount") or 0):
                break
        return rows
    if ats == "paylocity":
        return parse_paylocity(http.get(f"https://recruiting.paylocity.com/recruiting/jobs/All/{slug}", check_bot=False).text, company)
    if ats == "recruitee":
        return parse_recruitee(http.get_json(f"https://{slug}.recruitee.com/api/offers/"), company)
    if ats == "teamtailor":
        return parse_teamtailor(http.get(f"https://{slug}.teamtailor.com/jobs.rss", check_bot=False).text, company)
    if ats == "bamboohr":
        return parse_bamboohr(http.get_json(f"https://{slug}.bamboohr.com/careers/list"), slug, company)
    if ats == "pinpoint":
        return parse_pinpoint(http.get_json(f"https://{slug}.pinpointhq.com/postings.json"), slug, company)
    if ats == "breezy":
        return parse_breezy(http.get_json(f"https://{slug}.breezy.hr/json"), company)
    if ats == "personio":
        return parse_personio(http.get(f"https://{slug}.jobs.personio.de/xml", check_bot=False).text, slug, company)
    if ats == "jibe":
        http.get(f"https://{slug}/jobs")  # the visitor page first, as a browser would
        rows, seen = [], set()
        for page in range(1, 2 if text else 4):
            d = http.get_json(f"https://{slug}/api/jobs", params={"keywords": text, "page": page, "limit": 100})
            got = [r for r in parse_jibe(d, slug, company) if r["req_id"] not in seen]
            seen.update(r["req_id"] for r in got)
            rows += got
            if len(d.get("jobs") or []) < 100:
                break
        return rows
    if ats == "ukg":
        host, tenant, guid = slug.split("|")
        url = f"https://{host}/{tenant}/JobBoard/{guid}/JobBoardView/LoadSearchResults"
        rows, skip = [], 0
        while skip < (100 if text else 300):
            d = http.post_json(url, ultipro_payload(skip, query=text))
            got = parse_ultipro(d, host, tenant, guid, company)
            rows += got
            skip += 50
            if len(got) < 50 or skip >= (d.get("totalCount") or 0):
                break
        return rows
    if ats == "adp":
        rows = []
        for lang in ("en_US", "en_CA"):  # Canadian tenants only answer with en_CA
            for skip in range(0, 200, 20):  # 20 to a page, counted from 1
                d = http.get_json(ADP_BASE, params={"cid": slug, "ccId": "19000101_000001", "lang": lang, "locale": lang,
                                                    "$top": 20, "$skip": skip + 1 if skip else None})
                got = parse_adp(d, slug, company)
                rows += got
                if len(got) < 20 or skip + 20 >= int((d.get("meta") or {}).get("totalNumber") or 0):
                    break
            if rows:
                break
        return rows
    if ats == "workday":
        tenant, wd, site = slug.split("|")
        url = f"https://{tenant}.{wd}.myworkdayjobs.com/wday/cxs/{tenant}/{site}/jobs"
        rows, off, total = [], 0, 0
        while off < (60 if text else 200):
            d = http.post_json(url, {"appliedFacets": {}, "limit": 20, "offset": off, "searchText": text}, use_cache=False)
            got = parse_workday(d, tenant, wd, site, company)
            rows += got
            off += 20
            total = total or int(d.get("total") or 0)  # only the first page gives the total
            if not got or off >= total:
                break
        return rows
    if ats in ats_html.FAMILIES:
        return ats_html.board(ats, slug, company, http, text)
    if ats in BY_HAND:
        raise ByHand(BY_HAND[ats])
    raise ValueError(f"unknown ATS family: {ats}")


class ByHand(Exception):
    """The board exists but has no public feed; the person checks it in a browser."""


def details(row: dict, http) -> str:
    """Fetch the full description for one row whose list feed had none. Returns '' when it cannot."""
    from . import ats_html
    url = row.get("url") or ""
    fam = row.get("ats")
    try:
        if fam == "workday":
            m = re.match(r"https://([^.]+)\.(wd\d+)\.myworkdayjobs\.com/(?:[a-z]{2}-[A-Z]{2}/)?([^/]+)(/job/.+)$", url)
            if m:
                api = f"https://{m.group(1)}.{m.group(2)}.myworkdayjobs.com/wday/cxs/{m.group(1)}/{m.group(3)}{m.group(4)}"
                data = http.get_json(api)
                info = data.get("jobPostingInfo") or {}
                more = [str(x) for x in info.get("additionalLocations") or []]
                if re.fullmatch(r"\s*\d+ locations?\s*", str(row.get("location") or ""), re.I) and info.get("location"):
                    row["location"] = "; ".join([str(info["location"])] + more[:8])  # the list only said "3 Locations"
                    row["country"] = row.get("country") or infer_country(row["location"], None)
                return parse_workday_detail(data)
        if fam == "oracle":
            m = re.match(r"https://([^/]+)/hcmUI/CandidateExperience/en/sites/([^/]+)/job/(\w+)", url)
            if m:
                d = http.get_json(f"https://{m.group(1)}/hcmRestApi/resources/latest/recruitingCEJobRequisitionDetails?expand=all&onlyData=true"
                                  f"&finder=ById;Id=%22{m.group(3)}%22,siteNumber={m.group(2)}")
                j = (d.get("items") or [{}])[0]
                return strip_html("\n".join(str(j.get(k) or "") for k in ("ExternalDescriptionStr", "ExternalResponsibilitiesStr",
                                                                           "ExternalQualificationsStr")))[:6000]
        if fam == "paylocity":
            from . import pages
            return pages.detail(url, http).get("description") or ""
        if fam == "smartrecruiters":
            m = re.match(r"https://jobs\.smartrecruiters\.com/([^/]+)/(\w+)", url)
            if m:
                return parse_smartrecruiters_detail(
                    http.get_json(f"https://api.smartrecruiters.com/v1/companies/{m.group(1)}/postings/{m.group(2)}"))
        if fam in ats_html.DETAIL:
            return ats_html.detail(fam, http.get(url).text)
    except Exception:  # noqa: BLE001  (a missing description never stops the search)
        return ""
    return ""
