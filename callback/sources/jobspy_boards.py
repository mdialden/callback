"""Indeed, LinkedIn, Glassdoor, ZipRecruiter, Google Jobs, Bayt (Gulf) and Naukri (India) through python-jobspy,
when installed.

The installer adds python-jobspy. Without it the sources report "not installed" and the search
carries on with the rest. LinkedIn here is the public job search only, never a logged-in session.
"""
from __future__ import annotations

import re

from ..http import Blocked

REFUSED = re.compile(r"\b(30[1278]|401|403|429)\b|block|captcha|denied|forbidden|too many requests|rate.?limit", re.I)


class Failed(Exception):
    """The board answered with an error that is not a refusal. `rows` holds what was read before it."""

    def __init__(self, message: str, rows: list[dict]):
        super().__init__(message)
        self.rows = rows


class Refused(Blocked):
    def __init__(self, message: str, rows: list[dict]):
        super().__init__(message)
        self.rows = rows

SITES = {"indeed": "indeed", "linkedin": "linkedin", "glassdoor": "glassdoor", "ziprecruiter": "zip_recruiter",
         "google": "google", "bayt": "bayt", "naukri": "naukri"}
INDEED_COUNTRY = {"US": "USA", "CA": "Canada", "GB": "UK", "AU": "Australia", "IE": "Ireland", "NZ": "New Zealand"}


def available() -> bool:
    try:
        import jobspy  # noqa: F401
        return True
    except Exception:  # noqa: BLE001
        return False


def from_frame(df, site: str) -> list[dict]:
    from .base import make_row
    out = []
    for rec in df.to_dict("records"):
        def v(k):
            x = rec.get(k)
            return None if x is None or (isinstance(x, float) and x != x) else x
        pay = None
        if v("min_amount") and v("max_amount"):
            pay = f"{v('currency') or ''} {v('min_amount')}-{v('max_amount')} {v('interval') or ''}".strip()
        out.append(make_row(site, company=v("company") or "", title=v("title") or "", location=v("location") or "",
                            url=v("job_url") or "", apply_url=v("job_url_direct") or v("job_url"),
                            posted_at=str(v("date_posted")) if v("date_posted") else None,
                            description=v("description") or "", ats=site, remote=v("is_remote"), pay=pay,
                            req_id=v("id"), company_site=v("company_url_direct") or ""))
    return out


def search(site: str, term: str, place: str, country: str | None, hours_old: int = 720, results: int = 100,
           radius_km: float | None = None) -> list[dict]:
    from jobspy import scrape_jobs
    kw = dict(site_name=[SITES[site]], search_term=term, location=place or None, results_wanted=results,
              hours_old=hours_old, description_format="markdown")
    if site in ("indeed", "glassdoor") and country in INDEED_COUNTRY:
        kw["country_indeed"] = INDEED_COUNTRY[country]
    if radius_km and place:
        kw["distance"] = max(10, round(radius_km / 1.609))
    if site == "google":
        kw["google_search_term"] = f"{term} jobs near {place}" if place else f"{term} jobs"
    df = scrape_jobs(**kw)
    rows = from_frame(df, site)
    # The scraper does not raise when a site turns it away: it returns an empty table and notes the error.
    err = str((getattr(df, "attrs", None) or {}).get("errors", {}).get(SITES[site]) or "")
    if err and REFUSED.search(err):
        raise Refused(f"{site} refused automated reading: {err[:120]}", rows)
    if err:
        raise Failed(err[:160], rows)
    return rows
