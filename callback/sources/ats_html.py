"""Employer boards that publish plain HTML lists instead of JSON: iCIMS, Jobvite, NEOGOV (GovernmentJobs),
HRsmart (BC Public Service and other public bodies) and JazzHR. Stdlib regex parsing, no extra packages.

Each parse_<ats>(html, ...) is pure and tested on fixtures; board() fetches politely through http.
"""
from __future__ import annotations

import re
from datetime import datetime
from urllib.parse import quote_plus

from .base import make_row, relative_date, strip_html

FAMILIES = ("icims", "jobvite", "neogov", "hrsmart", "jazzhr")


def _txt(s: str | None) -> str:
    return re.sub(r"\s+", " ", strip_html(s or "")).strip()


# ------------------------------------------------------------------------------ iCIMS

def parse_icims(html: str, company: str) -> list[dict]:
    out = []
    for card in re.split(r'<li class="iCIMS_JobCardItem"[^>]*>', html)[1:]:
        a = re.search(r'<a href="([^"]*/jobs/(\d+)/[^"]*)"[^>]*class="iCIMS_Anchor"[^>]*>(.*?)</a>', card, re.S) or \
            re.search(r'<a[^>]*href="([^"]*/jobs/(\d+)/[^"]*)"[^>]*>(.*?)</a>', card, re.S)
        if not a:
            continue
        href = re.sub(r"\?.*$", "", a.group(1))
        h3 = re.search(r"<h3[^>]*>(.*?)</h3>", a.group(3), re.S)
        title = _txt(h3.group(1) if h3 else a.group(3)).replace("Job Title", "").strip()
        fields = {}
        for k, v in re.findall(r"<dt[^>]*>(.*?)</dt>\s*<dd[^>]*>(.*?)</dd>", card, re.S):
            fields[_txt(k).lower()] = _txt(v)
        def head(side):
            m = re.search(rf'header {side}">.*?<span class="sr-only[^"]*">[^<]*</span>\s*<span[^>]*>(.*?)</span>', card, re.S)
            return _txt(m.group(1)) if m else ""
        city = head("right")
        loc = ", ".join(x for x in [fields.get("work location"), city] if x)
        out.append(make_row("icims", company=company, title=title, location=loc, url=href, ats="icims",
                            req_id=head("left") or a.group(2), employment_type=fields.get("job status")))
    return out


def detail_icims(html: str) -> str:
    m = re.search(r'class="iCIMS_JobContent[^"]*"[^>]*>(.*)', html, re.S)
    return _txt(m.group(1)[:20000]) if m else ""


# ------------------------------------------------------------------------------ Jobvite

def parse_jobvite(html: str, slug: str, company: str) -> list[dict]:
    out, seen = [], set()
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", html, re.S):
        a = re.search(r'<td class="jv-job-list-name">\s*<a href="([^"]+)"[^>]*>(.*?)</a>', row, re.S)
        if not a or a.group(1) in seen:
            continue
        href = a.group(1)
        seen.add(href)
        tds = re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)
        loc_m = re.search(r'<td class="jv-job-list-location">(.*?)</td>', row, re.S)
        loc = re.sub(r"\s*,\s*", ", ", _txt(loc_m.group(1))).strip(", ") if loc_m else ""
        posted = None
        if len(tds) >= 3:
            try:
                posted = datetime.strptime(_txt(tds[1]), "%b %d, %Y").strftime("%Y-%m-%d")
            except ValueError:
                posted = None
        url = "https://jobs.jobvite.com" + href if href.startswith("/") else href
        out.append(make_row("jobvite", company=company, title=_txt(a.group(2)), location=loc, url=url,
                            apply_url=url + "/apply", posted_at=posted, ats="jobvite", req_id=href.rstrip("/").split("/")[-1]))
    return out


def detail_jobvite(html: str) -> str:
    m = re.search(r'class="jv-job-detail-description"[^>]*>(.*?)</div>\s*(?:<div class="jv-job-detail|</div>)', html, re.S)
    return _txt(m.group(1)) if m else ""


# ------------------------------------------------------------------------------ NEOGOV / GovernmentJobs

def parse_neogov(html: str, company: str) -> list[dict]:
    out = []
    for jid, body in re.findall(r'<li class="list-item" data-job-id="(\d+)"[^>]*>(.*?)(?=<li class="list-item" data-job-id=|\Z)',
                                html, re.S):
        a = re.search(r'<a[^>]*class="item-details-link"[^>]*href="([^"]+)"[^>]*>(.*?)</a>', body, re.S) or \
            re.search(r'<a[^>]*href="([^"]+)"[^>]*class="item-details-link"[^>]*>(.*?)</a>', body, re.S)
        if not a:
            continue
        dept_attr = re.search(r'data-department-name="([^"]*)"', body)
        meta_ul = re.search(r'<ul class="list-meta">(.*?)</ul>', body, re.S)
        metas = [_txt(x) for x in re.findall(r"<li[^>]*>(.*?)</li>", meta_ul.group(1), re.S)] if meta_ul else []
        loc = metas[0] if metas else ""
        dept = next((m.split(":", 1)[1].strip() for m in metas if m.lower().startswith("department:")), "") or \
            (_txt(dept_attr.group(1)) if dept_attr else "")
        pay = next((m for m in metas if "$" in m or "£" in m), None)
        entry = re.search(r'<div class="list-entry">(.*?)</div>', body, re.S)
        posted = re.search(r'<span class="list-entry-starts">(.*?)</span>\s*</span>', body, re.S) or \
            re.search(r'<span class="list-entry-starts">(.*?)</span>', body, re.S)
        href = a.group(1)
        url = "https://www.governmentjobs.com" + href if href.startswith("/") else href
        name = company + (f" ({dept})" if dept and dept.lower() not in company.lower() else "")
        out.append(make_row("neogov", company=name, title=_txt(a.group(2)), location=loc, url=url, apply_url=url + "/apply",
                            posted_at=relative_date(_txt(posted.group(1))) if posted else None,
                            description=_txt(entry.group(1)) if entry else "", ats="neogov", req_id=jid, pay=pay))
    return out


# ------------------------------------------------------------------------------ HRsmart (BC Public Service, ...)

def parse_hrsmart(html: str, tenant: str, company: str) -> list[dict]:
    t = re.search(r'<table id="jobSearchResultsGrid_table".*?</table>', html, re.S)
    if not t:
        return []
    table = t.group(0)
    heads = [_txt(h).lower() for h in re.findall(r"<th[^>]*>(.*?)</th>", table, re.S)]
    body = table.split("<tbody", 1)[-1]
    out = []
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", body, re.S):
        tds = re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S)
        a = re.search(r'<a href="([^"]*/Posting/view/\d+)"[^>]*>(.*?)</a>', tr, re.S)
        if not a or len(tds) < 3:
            continue
        cell = {heads[i] if i < len(heads) else str(i): td for i, td in enumerate(tds)}

        def col(key, sep=" "):
            td = next((v for h, v in cell.items() if key in h), None)
            if td is None:
                return ""
            return sep.join(_txt(x) for x in re.split(r"<br\s*/?>", td) if _txt(x))
        org = col("ministry") or col("organization") or col("department")
        loc = col("location", "; ").replace(" (Primary)", "")
        opened = col("date opened") or col("posted")
        posted = None
        try:
            posted = datetime.strptime(opened, "%m/%d/%Y").strftime("%Y-%m-%d")
        except ValueError:
            pass
        closes = None
        try:
            closes = datetime.strptime(col("close date"), "%m/%d/%Y").strftime("%Y-%m-%d")
        except ValueError:
            pass
        wo = col("work options").lower()
        out.append(make_row("hrsmart", company=f"{company} ({org})" if org else company, title=_txt(a.group(2)),
                            location=loc, url=f"https://{tenant}.hua.hrsmart.com" + a.group(1), posted_at=posted,
                            ats="hrsmart", remote=True if "remote" in wo else (False if wo == "on-site" else None),
                            req_id=col("req") or None, closes_at=closes, union=col("union") or None))
    return out


# ------------------------------------------------------------------------------ JazzHR (applytojob.com)

def parse_jazzhr(html: str, slug: str, company: str) -> list[dict]:
    out, seen = [], set()
    for m in re.finditer(r'<a[^>]*href="(https?://[a-z0-9-]+\.applytojob\.com/apply/([A-Za-z0-9]+)/[^"]*)"[^>]*>(.*?)</a>',
                         html, re.S):
        url, jid, title = m.group(1), m.group(2), _txt(m.group(3))
        if jid in seen or not title or title.lower() in ("apply", "apply now", "view"):
            continue
        seen.add(jid)
        tail = html[m.end():m.end() + 800]
        li = re.search(r'''<ul class=["']list-inline[^"']*["']>(.*?)</ul>''', tail, re.S)
        bits = [_txt(x) for x in re.findall(r"<li[^>]*>(.*?)</li>", li.group(1), re.S)] if li else []
        out.append(make_row("jazzhr", company=company, title=title, location=bits[0] if bits else "", url=url,
                            ats="jazzhr", req_id=jid, employment_type=bits[2] if len(bits) > 2 else None))
    return out


def detail_jazzhr(html: str) -> str:
    m = re.search(r'id="job-description"[^>]*>(.*?)</div>', html, re.S)
    return _txt(m.group(1)) if m else ""


def detail_jobbank(html: str) -> str:
    from .boards import detail_jobbank as d
    return d(html)


DETAIL = {"icims": detail_icims, "jobvite": detail_jobvite, "jazzhr": detail_jazzhr, "jobbank": detail_jobbank}


def detail(fam: str, html: str) -> str:
    return DETAIL[fam](html)[:6000]


# ------------------------------------------------------------------------------ fetch

def board(ats: str, slug: str, company: str, http, text: str = "") -> list[dict]:
    if ats == "icims":
        base = f"https://{slug}.icims.com/jobs/search?ss=1&in_iframe=1"
        q = f"&searchKeyword={quote_plus(text)}" if text else ""
        rows, seen = [], set()
        for page in range(3):
            got = parse_icims(http.get(base + q + (f"&pr={page}" if page else "")).text, company)
            new = [r for r in got if r["url"] not in seen]
            seen.update(r["url"] for r in new)
            rows += new
            if len(got) < 20 or not new:
                break
        return rows
    if ats == "jobvite":
        return parse_jobvite(http.get(f"https://jobs.jobvite.com/{slug}/jobs").text, slug, company)
    if ats == "neogov":
        rows, seen = [], set()
        for page in range(1, 5):
            html = http.get("https://www.governmentjobs.com/careers/home/index",
                            params={"agency": slug, "sort": "PostingDate", "isDescendingSort": "true", "page": page,
                                    "keyword": text},
                            headers={"X-Requested-With": "XMLHttpRequest"}).text
            got = [r for r in parse_neogov(html, company) if r["req_id"] not in seen]
            seen.update(r["req_id"] for r in got)
            rows += got
            if len(got) < 10:
                break
        return rows
    if ats == "hrsmart":
        rows = []
        for page in range(1, 9):
            html = http.get(f"https://{slug}.hua.hrsmart.com/hr/ats/JobSearch/viewAll/"
                            f"jobSearchPaginationExternal_pageSize:100/jobSearchPaginationExternal_page:{page}").text
            got = parse_hrsmart(html, slug, company)
            rows += got
            if len(got) < 100:
                break
        return rows
    if ats == "jazzhr":
        return parse_jazzhr(http.get(f"https://{slug}.applytojob.com/apply").text, slug, company)
    raise ValueError(f"unknown ATS family: {ats}")
