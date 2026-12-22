"""Public job boards: remote boards (JSON and RSS), government job banks and national boards. Read-only,
no login.

Free keys, read from the environment; without one the board reports "needs key" and is skipped:
  USAJOBS_API_KEY + USAJOBS_EMAIL (developer.usajobs.gov), ADZUNA_APP_ID + ADZUNA_APP_KEY
  (developer.adzuna.com, 20 countries), JOOBLE_API_KEY (jooble.org/api/about).
Job Bank (Canada) and Find a Job (UK) are read from their public search pages at the slow government pace
(20 seconds between pages). NHS Jobs (UK) has a public XML search.
"""
from __future__ import annotations

import html as html_lib
import json
import os
import re
import xml.etree.ElementTree as ET

from .base import COUNTRY_WORDS, iso_date, make_row, strip_html


def one_country(location: str) -> str | None:
    """The country a remote posting is limited to, only when exactly one is named ('USA, Canada' -> None)."""
    hits = {cc for cc, rx in COUNTRY_WORDS if re.search(rx, location or "", re.I)}
    return hits.pop() if len(hits) == 1 else None


PROVINCES = {"british columbia": "BC", "alberta": "AB", "saskatchewan": "SK", "manitoba": "MB", "ontario": "ON",
             "quebec": "QC", "québec": "QC", "new brunswick": "NB", "nova scotia": "NS", "prince edward island": "PE",
             "newfoundland": "NL", "yukon": "YT", "northwest territories": "NT", "nunavut": "NU"}


def province_of(place: str) -> str | None:
    p = (place or "").strip()
    m = re.search(r"(?:,|\()\s*([A-Z]{2})\)?\s*$", p)
    if m and m.group(1) in set(PROVINCES.values()):
        return m.group(1)
    low = p.lower()
    return next((code for name, code in PROVINCES.items() if name in low), None)


PLACE_IGNORED = ("charityvillage",)  # searched by words only


def place_scope(name: str, place: str) -> str:
    """What a board really searches by: Job Bank by province, word-only boards not by place at all."""
    if name in PLACE_IGNORED:
        return ""
    if name == "jobbank":
        return province_of(place) or place
    return place


def _remote_rows(rows: list[dict]) -> list[dict]:
    for r in rows:
        r["country"] = one_country(r.get("location") or "")
    return rows


# ---------------------------------------------------------------- remote boards

def _parse_remotive(data: dict) -> list[dict]:
    return [make_row("remotive", company=j.get("company_name", ""), title=j.get("title", ""),
                     location=j.get("candidate_required_location") or "Remote", url=j.get("url", ""),
                     posted_at=j.get("publication_date"), description=j.get("description") or "", ats="remotive",
                     remote=True, pay=j.get("salary") or None, req_id=j.get("id"))
            for j in data.get("jobs", [])]


def _parse_remoteok(data: list) -> list[dict]:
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


def detail_jobbank(html: str) -> str:
    """Full text of one Job Bank posting page (the hidden schema.org description span)."""
    m = re.search(r'<span[^>]*property="description"[^>]*>(.*?)</span>', html, re.S)
    return strip_html(m.group(1)) if m else ""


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


# ---------------------------------------------------------------- more remote boards

def _parse_himalayas(data: dict) -> list[dict]:
    out = []
    for j in data.get("jobs", []):
        pay = None
        if j.get("minSalary") and j.get("maxSalary"):
            pay = f"{j.get('currency') or ''} {j['minSalary']}-{j['maxSalary']} {j.get('salaryPeriod') or ''}".strip()
        where = ", ".join(j.get("locationRestrictions") or []) or "Anywhere"
        url = j.get("guid") or j.get("applicationLink") or ""
        out.append(make_row("himalayas", company=j.get("companyName", ""), title=j.get("title", ""),
                            location=f"Remote ({where})", url=url, apply_url=j.get("applicationLink") or url,
                            posted_at=j.get("pubDate"), description=j.get("description") or j.get("excerpt") or "",
                            ats="himalayas", remote=True, pay=pay, req_id=url,
                            country=(j.get("locationRestrictions") or [None])[0] if len(j.get("locationRestrictions") or []) == 1 else None,
                            employment_type=j.get("employmentType"), allowed_locations=j.get("locationRestrictions") or []))
    return out


def _parse_jobicy(data: dict) -> list[dict]:
    out = []
    for j in data.get("jobs", []):
        pay = None
        if j.get("annualSalaryMin") and j.get("annualSalaryMax"):
            pay = f"{j.get('salaryCurrency') or ''} {j['annualSalaryMin']}-{j['annualSalaryMax']} per year".strip()
        geo = j.get("jobGeo") or "Anywhere"
        out.append(make_row("jobicy", company=j.get("companyName", ""), title=j.get("jobTitle", ""),
                            location=f"Remote ({geo})", url=j.get("url", ""), posted_at=j.get("pubDate"),
                            description=j.get("jobDescription") or j.get("jobExcerpt") or "", ats="jobicy", remote=True,
                            pay=pay, req_id=j.get("id"),
                            employment_type=", ".join(j.get("jobType") or []) if isinstance(j.get("jobType"), list) else j.get("jobType")))
    return out


# ---------------------------------------------------------------- startup and tech boards

def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")


def _apollo(html: str) -> dict:
    m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', html or "", re.S)
    if not m:
        return {}
    try:
        d = json.loads(m.group(1))
    except ValueError:
        return {}
    ap = ((d.get("props") or {}).get("pageProps") or {}).get("apolloState") or {}
    return ap.get("data") if isinstance(ap.get("data"), dict) else ap


def parse_wellfound(html: str) -> list[dict]:
    """Role and location pages (wellfound.com/role/r/<role>, /role/l/<role>/<city>): the page's own Apollo data."""
    data = _apollo(html)
    out, seen = [], set()

    def deref(x):
        return data.get(x["__ref"], {}) if isinstance(x, dict) and "__ref" in x else x

    for key, st in data.items():
        if not isinstance(st, dict) or not str(st.get("__typename") or key).startswith("StartupResult"):
            continue
        for ref in st.get("highlightedJobListings") or []:
            j = deref(ref) or {}
            if not j.get("title") or j.get("id") in seen:
                continue
            seen.add(j.get("id"))
            locs = j.get("locationNames") or []
            if isinstance(locs, dict):
                locs = locs.get("json") or []
            url = f"https://wellfound.com/jobs/{j.get('id')}-{j.get('slug') or _slug(j['title'])}"
            out.append(make_row("wellfound", company=st.get("name") or "", title=j["title"], location=", ".join(locs),
                                url=url, posted_at=j.get("liveStartAt"), description=j.get("description") or "",
                                ats="wellfound", remote=bool(j.get("remote")) or None, pay=j.get("compensation") or None,
                                req_id=j.get("id"), employment_type=j.get("jobType") or None))
    return out


def parse_builtin(html: str) -> list[dict]:
    out = []
    for card in re.split(r'<div[^>]+id="job-card-', html or "")[1:]:
        jid = re.match(r"(\d+)", card)
        m = re.search(r'<a[^>]*href="([^"]+)"[^>]*data-id="job-card-title"[^>]*>(.*?)</a>', card, re.S) or \
            re.search(r'<a[^>]*data-id="job-card-title"[^>]*href="([^"]+)"[^>]*>(.*?)</a>', card, re.S)
        if not m:
            continue
        href, title = m.group(1), strip_html(m.group(2))
        co = re.search(r'data-id="company-title"[^>]*>(.*?)</', card, re.S)

        def after(icon):
            x = re.search(icon + r'.*?</i>\s*</div>\s*<div[^>]*>\s*<span[^>]*>(.*?)</span>', card, re.S) or \
                re.search(icon + r'.*?<span[^>]*>(.*?)</span>', card, re.S)
            return strip_html(x.group(1)) if x else ""
        where, mode, pay = after("fa-location-dot"), after("fa-house-building"), after("fa-sack-dollar")
        url = href if href.startswith("http") else "https://builtin.com" + href
        out.append(make_row("builtin", company=strip_html(co.group(1)) if co else "", title=title, location=where,
                            url=url, ats="builtin", default_country="US", pay=pay if re.search(r"\d", pay or "") else None,
                            remote=True if re.search(r"remote", mode, re.I) else (False if mode else None),
                            req_id=jid.group(1) if jid else None))
    return out


YC_ROLES = {  # ycombinator.com/jobs/role/<role>: the public pages (workatastartup.com itself needs a YC sign-in)
    "software-engineer": r"engineer|developer|software|devops|data|machine learning|\bml\b",
    "design": r"design|ux|ui\b", "product-manager": r"product", "marketing": r"marketing|growth|content|brand|seo",
    "sales": r"sales|account|business development|\bsdr\b|\bbdr\b", "operations": r"operations|\bops\b|office|admin",
    "recruiting-hr": r"recruit|talent|people|\bhr\b", "support": r"support|customer|success",
    "finance": r"finance|accounting|bookkeep|controller",
}


def yc_role(term: str) -> str:
    return next((r for r, rx in YC_ROLES.items() if re.search(rx, term or "", re.I)), "")


def _data_page(page: str) -> dict:
    m = re.search(r'data-page="([^"]+)"', page or "")
    if not m:
        return {}
    try:
        return json.loads(html_lib.unescape(m.group(1)))
    except ValueError:
        return {}


def parse_ycjobs(page: str) -> list[dict]:
    """Role pages on ycombinator.com/jobs (the page's own data-page JSON). Applying needs a free YC account,
    or the company's own site."""
    out = []
    for j in ((_data_page(page).get("props") or {}).get("jobPostings") or []):
        if not isinstance(j, dict) or not j.get("title") or j.get("type") == "Internship":
            continue
        u = j.get("url") or ""
        url = u if u.startswith("http") else "https://www.ycombinator.com" + u
        out.append(make_row("ycjobs", company=j.get("companyName") or "", title=j["title"], location=j.get("location") or "",
                            url=url, description=j.get("companyOneLiner") or "", ats="ycjobs",
                            pay=j.get("salaryRange") or None, req_id=j.get("id"),
                            apply_note="Applying on YC needs a free YC account; the company's own site is the other way in."))
    return out


def parse_superpath(xml_text: str) -> list[dict]:
    """Superpath's content-marketing board (public RSS). Titles read 'Title @ Company'."""
    root = ET.fromstring(xml_text.encode("utf-8"))
    out = []
    for it in root.iter("item"):
        t = strip_html(it.findtext("title") or "")
        title, _, company = t.rpartition(" @ ")
        if not title:
            title, company = t, ""
        desc = strip_html(it.findtext("description") or "")
        loc = (re.search(r"Location:\s*([^\n]+?)(?:\s+Salary:|$)", desc, re.M) or [None, ""])[1].strip()
        pay = (re.search(r"Salary:\s*([^\n]+?)(?:\s+Location:|$)", desc, re.M) or [None, ""])[1].strip()
        out.append(make_row("superpath", company=company, title=title, location=loc or "Remote", url=it.findtext("link") or "",
                            posted_at=it.findtext("pubDate"), description=desc, ats="superpath", pay=pay or None,
                            req_id=it.findtext("guid")))
    return out


# ---------------------------------------------------------------- national boards with public feeds or free keys

def parse_nhsjobs(xml_text: str) -> list[dict]:
    root = ET.fromstring(xml_text.encode("utf-8"))
    out = []
    for v in root.iter("vacancyDetails"):
        locs = [l.text or "" for l in v.iter("location")]
        out.append(make_row("nhsjobs", company=v.findtext("employer") or "", title=v.findtext("title") or "",
                            location="; ".join(l for l in locs if l), url=v.findtext("url") or "",
                            posted_at=v.findtext("postDate"), description=v.findtext("description") or "", ats="nhsjobs",
                            country="GB", req_id=v.findtext("reference") or v.findtext("id"),
                            pay=v.findtext("salary") or None, closes_at=iso_date(v.findtext("closeDate")),
                            employment_type=v.findtext("type")))
    return out


def parse_adzuna(data: dict, country: str | None = None) -> list[dict]:
    out = []
    for j in data.get("results", []):
        pay = None
        if j.get("salary_min") and j.get("salary_max"):
            pay = f"{int(j['salary_min'])}-{int(j['salary_max'])}" + (" (estimated)" if str(j.get("salary_is_predicted")) == "1" else "")
        out.append(make_row("adzuna", company=(j.get("company") or {}).get("display_name", ""), title=j.get("title", ""),
                            location=(j.get("location") or {}).get("display_name", ""), url=j.get("redirect_url", ""),
                            posted_at=j.get("created"), description=j.get("description") or "", ats="adzuna",
                            country=country, req_id=j.get("id"), pay=pay,
                            employment_type=" ".join(x for x in [j.get("contract_type"), j.get("contract_time")] if x) or None))
    return out


def parse_jooble(data: dict, country: str | None = None) -> list[dict]:
    return [make_row("jooble", company=j.get("company") or "", title=strip_html(j.get("title") or ""),
                     location=j.get("location") or "", url=j.get("link") or "", posted_at=j.get("updated"),
                     description=j.get("snippet") or "", ats="jooble", pay=j.get("salary") or None,
                     default_country=country, req_id=j.get("id"), employment_type=j.get("type") or None)
            for j in data.get("jobs", [])]


def parse_charityvillage(html: str) -> list[dict]:
    m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', html, re.S)
    if not m:
        return []
    d = json.loads(m.group(1))
    jobs = (((d.get("props") or {}).get("pageProps") or {}).get("data") or {}).get("jobs") or {}
    out = []
    for p in jobs.get("pages") or []:
        addr = p.get("address") or []
        loc = "; ".join(a if isinstance(a, str) else str(a) for a in addr)
        url = p.get("absoluteUrl") or ("https://charityvillage.com" + ((p.get("url") or {}).get("path") or ""))
        out.append(make_row("charityvillage", company=p.get("organization") or (p.get("organizationProfile") or {}).get("name") or "",
                            title=p.get("title", ""), location=loc, url=url, apply_url=p.get("linkUrl") or url,
                            posted_at=p.get("published"), ats="charityvillage", country="CA", req_id=p.get("id"),
                            closes_at=iso_date((p.get("expiration") or "")[:10]), pay=p.get("salaryRangeFree") or None))
    return out


# ---------------------------------------------------------------- fetchers

ADZUNA_COUNTRIES = {"US": "us", "CA": "ca", "GB": "gb", "AU": "au", "NZ": "nz", "IE": "ie", "DE": "de", "FR": "fr",
                    "IN": "in", "SG": "sg", "ZA": "za", "NL": "nl", "PL": "pl", "IT": "it", "ES": "es", "AT": "at",
                    "BE": "be", "BR": "br", "CH": "ch", "MX": "mx"}


def _keyword_filter(rows: list[dict], term: str) -> list[dict]:
    if not term:
        return rows
    words = [w for w in re.split(r"\W+", term.lower()) if len(w) > 2]
    return [r for r in rows if all(w in (r["title"] + " " + r["description"]).lower() for w in words)]


def fetch_board(name: str, http, term: str = "", place: str = "", country: str = "") -> list[dict]:
    country = (country or "").upper()[:2].replace("UK", "GB")
    if name == "remotive":
        return parse_remotive(http.get_json("https://remotive.com/api/remote-jobs", params={"search": term, "limit": 100}))
    if name == "remoteok":
        return _keyword_filter(parse_remoteok(http.get_json("https://remoteok.com/api")), term)
    if name == "weworkremotely":
        return _keyword_filter(parse_rss(http.get("https://weworkremotely.com/remote-jobs.rss", check_bot=False).text,
                                         "weworkremotely"), term)
    if name == "arbeitnow":
        return _keyword_filter(parse_arbeitnow(http.get_json("https://www.arbeitnow.com/api/job-board-api")), term)
    if name == "himalayas":
        if term:
            rows = []
            for page in (1, 2, 3):
                params = {"q": term, "page": page}
                if country:
                    params["country"] = country  # roles open to people in that country
                got = parse_himalayas(http.get_json("https://himalayas.app/jobs/api/search", params=params))
                rows += got
                if len(got) < 20:
                    break
            return rows
        return parse_himalayas(http.get_json("https://himalayas.app/jobs/api", params={"limit": 100}))
    if name == "wellfound":
        role = _slug(term or "software engineer")
        city = _slug(place.split(",")[0]) if place else ""
        url = f"https://wellfound.com/role/l/{role}/{city}" if city else f"https://wellfound.com/role/r/{role}"
        return parse_wellfound(http.get(url).text)
    if name == "builtin":
        params = {"search": term} if term else {}
        if not place:
            return parse_builtin(http.get("https://builtin.com/jobs/remote", params=params).text)
        return parse_builtin(http.get("https://builtin.com/jobs", params={**params, "city": place.split(",")[0].strip()}).text)
    if name == "ycjobs":
        role = yc_role(term)
        if not role:
            return []  # no YC role page for this kind of work
        rows = parse_ycjobs(http.get(f"https://www.ycombinator.com/jobs/role/{role}").text)
        if not place:
            rows += parse_ycjobs(http.get(f"https://www.ycombinator.com/jobs/role/{role}/remote").text)
        return _keyword_filter(rows, term) if len(rows) > 40 else rows
    if name == "superpath":
        return _keyword_filter(parse_superpath(http.get("https://jobs.superpath.co/api/rss.xml", check_bot=False).text), term)
    if name == "jobicy":
        params = {"count": 100}
        if term:
            params["tag"] = term
        return parse_jobicy(http.get_json("https://jobicy.com/api/v2/remote-jobs", params=params))
    if name == "jobbank":
        params = {"searchstring": term, "sort": "D"}
        prov = province_of(place)
        if prov:
            params["fprov"] = prov  # Job Bank ignores the city without a browser session; the province filter works
        elif place:
            params["locationstring"] = place
        rows = parse_jobbank(http.get("https://www.jobbank.gc.ca/jobsearch/jobsearch", params=params).text)
        # Job Bank can ignore the place and answer nationwide; keep the person's province only.
        return [r for r in rows if f"({prov})" in r["location"]] if prov else rows
    if name == "findajob":
        return parse_findajob(http.get("https://findajob.dwp.gov.uk/search", params={"q": term, "w": place}).text)
    if name == "nhsjobs":
        return parse_nhsjobs(http.get("https://www.jobs.nhs.uk/api/v1/search_xml", check_bot=False,
                                      params={"keyword": term, "location": place}).text)
    if name == "charityvillage":
        return parse_charityvillage(http.get("https://charityvillage.com/search/", params={"search": term}).text)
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
    if name == "adzuna":
        app_id, app_key = os.environ.get("ADZUNA_APP_ID"), os.environ.get("ADZUNA_APP_KEY")
        if not app_id or not app_key:
            raise NeedsKey("Adzuna needs a free key: set ADZUNA_APP_ID and ADZUNA_APP_KEY (developer.adzuna.com)")
        cc = ADZUNA_COUNTRIES.get(country or "US")
        if not cc:
            return []
        return parse_adzuna(http.get_json(f"https://api.adzuna.com/v1/api/jobs/{cc}/search/1",
                                          params={"app_id": app_id, "app_key": app_key, "what": term, "where": place,
                                                  "results_per_page": 50, "max_days_old": 30,
                                                  "content-type": "application/json"}), country or "US")
    if name == "jooble":
        key = os.environ.get("JOOBLE_API_KEY")
        if not key:
            raise NeedsKey("Jooble needs a free key: set JOOBLE_API_KEY (jooble.org/api/about)")
        return parse_jooble(http.post_json(f"https://jooble.org/api/{key}", {"keywords": term, "location": place}), country or None)
    raise ValueError(f"unknown board: {name}")


class NeedsKey(Exception):
    pass


BOARDS = ("remotive", "remoteok", "weworkremotely", "arbeitnow", "himalayas", "jobicy", "wellfound", "builtin",
          "ycjobs", "superpath", "jobbank", "findajob", "nhsjobs", "charityvillage", "usajobs", "adzuna", "jooble")
BOARD_COUNTRY = {"builtin": "US", "jobbank": "CA", "findajob": "GB", "usajobs": "US", "nhsjobs": "GB", "charityvillage": "CA"}
TERM_IGNORED = ("remoteok", "weworkremotely", "arbeitnow", "superpath")  # one pull covers every term
REMOTE_BOARDS = ("remotive", "remoteok", "weworkremotely", "arbeitnow", "himalayas", "jobicy")


def parse_remotive(data) -> list[dict]:
    return _remote_rows(_parse_remotive(data))


def parse_remoteok(data) -> list[dict]:
    return _remote_rows(_parse_remoteok(data))


def parse_himalayas(data) -> list[dict]:
    return _remote_rows(_parse_himalayas(data))


def parse_jobicy(data) -> list[dict]:
    return _remote_rows(_parse_jobicy(data))
