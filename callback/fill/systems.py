"""Which way to apply, by the form system behind the posting. `fill` asks this before it opens anything and says why.

Routes (from quirks.json `route` / `route_why`, learned on real forms):
    tabs         Greenhouse, Ashby, Workday and any system without a known problem: filled in a tab, you press Submit
    apply_sheet  Workable, ClearCompany, Paylocity, JazzHR, Rippling: Cloudflare Turnstile blocks automated Chrome at
                 Submit, so you fill the form in your own browser from the apply sheet
    your_chrome  Lever (its anti-bot check rejects automation), Indeed, LinkedIn, Wellfound (your signed-in session):
                 open the link in your regular Chrome; the apply sheet has every answer ready
    jobbank      Canada's Job Bank: its own slow stager (`fill jobbank`), 20 s+ between pages, stops at a firewall page
    by_hand      Dayforce: forms refuse automated filling; apply by hand from the apply sheet
Non-online postings (email, phone, walk-in, paper, agency) keep their own route (routes.py).

Detection: the URL first (quirks `hosts`), then page markers when a page was read (a Turnstile widget on any page
sends it to apply_sheet; hCaptcha before the form, to your_chrome).

    r = systems.route_for(item, page_html=None)  -> {"route", "system", "why"}
"""
from __future__ import annotations

import re

from . import quirks, routes

TABS, SHEET, YOURS, JOBBANK, BY_HAND = "tabs", "apply_sheet", "your_chrome", "jobbank", "by_hand"
ROUTES = (TABS, SHEET, YOURS, JOBBANK, BY_HAND)
TURNSTILE_RE = re.compile(r"challenges\.cloudflare\.com/turnstile|class=[\"'][^\"']*cf-turnstile|data-sitekey=[\"'][^\"']+[\"'][^>]*turnstile", re.I)
HCAPTCHA_RE = re.compile(r"hcaptcha\.com/1/api|class=[\"'][^\"']*h-captcha", re.I)
MARKERS = [  # page text or HTML markers for systems whose URL hides behind the employer's domain
    ("workable", re.compile(r"apply\.workable\.com|workable-application|data-ui=\"application-form\"", re.I)),
    ("jazzhr", re.compile(r"applytojob\.com|resumator", re.I)),
    ("paylocity", re.compile(r"recruiting\.paylocity\.com", re.I)),
    ("rippling", re.compile(r"ats\.rippling\.com|rippling-ats", re.I)),
    ("clearcompany", re.compile(r"clearcompany\.com|hrmdirect\.com", re.I)),
    ("lever", re.compile(r"jobs\.lever\.co|lever-application", re.I)),
    ("greenhouse", re.compile(r"boards\.greenhouse\.io|job-boards\.greenhouse\.io|grnhse_app", re.I)),
    ("ashby", re.compile(r"jobs\.ashbyhq\.com|ashby-job-posting", re.I)),
    ("workday", re.compile(r"myworkdayjobs\.com|data-automation-id=\"(applyManually|progressBar)\"", re.I)),
    ("dayforce", re.compile(r"dayforcehcm\.com", re.I)),
    ("jobbank", re.compile(r"jobbank\.gc\.ca", re.I)),
]


def system_of(url: str, page_html: str | None = None, hint: str | None = None) -> str:
    name = quirks.detect(url, hint)
    if name or not page_html:
        return name
    return next((n for n, rx in MARKERS if rx.search(page_html)), "")


def route_for(item: dict, page_html: str | None = None) -> dict:
    """{"route", "system", "why"} for one tracker row or posting."""
    kind = routes.pick_route(item)
    url = str(item.get("apply_url") or item.get("apply_route") or item.get("url") or "")
    if kind != "online":
        return {"route": kind, "system": "", "why": f"the posting asks for {kind.replace('_', ' ')}: Callback makes the kit"}
    name = system_of(url, page_html, item.get("ats"))
    q = quirks.load().get(name) or {}
    route, why = q.get("route") or TABS, q.get("route_why") or "filled in a tab; you check it and press Submit"
    if page_html and route == TABS:
        if TURNSTILE_RE.search(page_html):
            route, why = SHEET, "a Cloudflare Turnstile check is on the page and blocks automated Chrome: fill it in your own browser from the apply sheet"
        elif HCAPTCHA_RE.search(page_html) and q.get("bot_check") != "at_submit":
            route, why = YOURS, "an hCaptcha check is on the page: open it in your regular Chrome; the apply sheet has the answers"
    return {"route": route, "system": name or "unknown", "why": why}


def split(items: list[dict]) -> tuple[list[dict], list[tuple[dict, dict]]]:
    """(for tabs, [(item, route) for everything else]) so `fill run` opens tabs only where they work."""
    tabs, other = [], []
    for it in items:
        r = route_for(it)
        (tabs if r["route"] == TABS else other).append(it if r["route"] == TABS else (it, r))
    return tabs, other


def say(r: dict) -> str:
    label = {TABS: "browser tab", SHEET: "apply sheet, your browser", YOURS: "your regular Chrome", JOBBANK: "Job Bank stager",
             BY_HAND: "by hand"}.get(r["route"], r["route"].replace("_", " "))
    return f"{label} ({r['system']}): {r['why']}" if r.get("system") else f"{label}: {r['why']}"
