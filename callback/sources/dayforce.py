"""Dayforce candidate portals, read in a headless browser (optional; `employers pull --browser`).

Dayforce portals (jobs.dayforcehcm.com/<lang>/<namespace>/<board>) render in the browser and refuse plain HTTP
readers, so by default they are "by hand". With --browser, Callback opens the portal in its own headless Chrome,
reads the JSON the page itself loads (`/jobposting/search`), and pages through with the portal's own Next button.
It reads only; it never applies, logs in or gets around a bot check (a check page ends the pull as blocked).

    rows = parse_search(json_data, company, ns, board)       pure, used by the tests
    rows = pull(ns, board, company, port=9335)               needs Chrome
"""
from __future__ import annotations

import json
import re
import time

from ..http import Blocked
from .base import iso_date, make_row, strip_html

PORTAL = "https://jobs.dayforcehcm.com/en-US/{ns}/{board}"
SEARCH_RE = re.compile(r"/jobposting/search", re.I)
CHECK_RE = re.compile(r"captcha|are you a robot|access denied|verify you are human|unusual traffic", re.I)
NEXT_JS = r"""
(() => { const li = document.querySelector('li.ant-pagination-next');
  if (!li || li.getAttribute('aria-disabled') === 'true' || li.classList.contains('ant-pagination-disabled')) return false;
  const b = li.querySelector('button') || li; b.click(); return true; })()
"""


def portal_url(ns: str, board: str) -> str:
    return PORTAL.format(ns=ns, board=board)


def parse_search(data, company: str, ns: str, board: str) -> list[dict]:
    posts = (data or {}).get("jobPostings") if isinstance(data, dict) else data
    out = []
    for p in posts or []:
        if not isinstance(p, dict) or not p.get("jobTitle"):
            continue
        locs = p.get("postingLocations") or []
        first = locs[0] if locs else {}
        loc = "; ".join(l.get("formattedAddress") or ", ".join(x for x in (l.get("cityName"), l.get("stateCode")) if x)
                        for l in locs if isinstance(l, dict))
        pid = p.get("jobPostingId")
        url = f"{portal_url(ns, board)}/jobs/{pid}" if pid else portal_url(ns, board)
        out.append(make_row(f"dayforce:{ns}", company=company, title=p.get("jobTitle", ""), location=loc, url=url,
                            posted_at=iso_date(str(p.get("postingStartTimestampUTC") or "")[:10]),
                            description=strip_html(p.get("jobDescription") or ""), ats="dayforce",
                            remote=True if p.get("hasVirtualLocation") else None,
                            country=(first.get("isoCountryCode") or None) if isinstance(first, dict) else None,
                            req_id=p.get("jobReqId") or pid))
    return out


def _bodies(tab, seen: set, wait: float) -> list:
    """JSON bodies of /jobposting/search responses that finished loading since the last look."""
    b = tab.b
    end = time.monotonic() + wait
    got = []
    while time.monotonic() < end:
        tab.eval("1")  # pumps the event queue
        reqs = {e["params"]["requestId"] for e in b.events if e.get("method") == "Network.responseReceived"
                and SEARCH_RE.search(e["params"].get("response", {}).get("url", ""))}
        done = {e["params"]["requestId"] for e in b.events if e.get("method") == "Network.loadingFinished"}
        for rid in sorted((reqs & done) - seen):
            seen.add(rid)
            try:
                body = tab.call("Network.getResponseBody", {"requestId": rid})
                got.append(json.loads(body.get("body") or "null"))
            except Exception:  # noqa: BLE001
                continue
        if got:
            return got
        time.sleep(0.3)
    return got


def pull(ns: str, board: str, company: str = "", port: int = 9335, max_pages: int = 10, headless: bool = True,
         browser=None, url: str | None = None, sleep=time.sleep) -> list[dict]:
    from ..fill import launch
    from ..fill.cdp import Browser
    proc = None
    if browser is None:
        proc = launch(port, headless=headless)
        browser = Browser(port)
    tab = browser.new_tab("about:blank")
    rows: list[dict] = []
    try:
        tab.call("Network.enable")
        browser.events.clear()
        tab.goto(url or portal_url(ns, board), wait=30)
        seen: set = set()
        for page in range(max_pages):
            bodies = _bodies(tab, seen, 20 if page == 0 else 10)
            if not bodies:
                text = tab.eval("(document.title + ' ' + (document.body ? document.body.innerText : '')).slice(0, 2000)") or ""
                if CHECK_RE.search(text):
                    raise Blocked(f"Dayforce showed a check page for {ns}/{board}; check it by hand")
                break
            for d in bodies:
                rows += parse_search(d, company or ns, ns, board)
            if len(browser.events) > 400:  # keep room for the next page's events
                browser.events.clear()
            if not tab.eval(NEXT_JS):
                break
            sleep(2.0)  # polite: one page at a time
    finally:
        try:
            tab.close()
        except Exception:  # noqa: BLE001
            pass
        if proc:
            browser.close()
            proc.terminate()
    seen_ids, out = set(), []
    for r in rows:
        if r["url"] not in seen_ids:
            seen_ids.add(r["url"])
            out.append(r)
    return out
