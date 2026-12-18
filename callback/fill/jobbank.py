"""Canada's Job Bank, at its own polite pace (`fill jobbank [ids]`, L4).

Job Bank keeps server-side session state and has a firewall that blocks fast clients, so it gets a stager of its
own instead of the tab filler:
- one tab, one posting at a time, at least 20 seconds (plus 0 to 8 seconds of jitter) between page loads;
- a firewall or block page stops the whole run at once: no retry, no way around it (RULES.md, Pacing);
- each posting page: "Show how to apply" is pressed (it only reveals text) and the employer's email and outside
  apply links are read. An email becomes the role's apply route (`mailto:`), so `fill kit <id>` makes the email
  draft. Callback drafts only; the person sends, or approves it for sending;
- a Direct Apply posting is opened at its apply page and filled from the answer bank, then left for the person:
  the "share my email with the employer" box and Submit are theirs. Only one Direct Apply is staged per run,
  because Job Bank's session follows one application at a time.

    howto = parse_howto(html_or_text)          -> {"emails": [...], "links": [...]}
"""
from __future__ import annotations

import random
import re
import time
from urllib.parse import urlparse

MIN_GAP, JITTER = 20.0, 8.0
WAF_RE = re.compile(r"fortiweb|web application firewall|the requested url was rejected|request (was )?blocked|access denied|"
                    r"unusual traffic|temporarily blocked|too many requests", re.I)
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
SKIP_EMAIL = re.compile(r"jobbank\.gc\.ca|canada\.ca|servicecanada|noreply|no-reply", re.I)
SKIP_LINK = re.compile(r"jobbank\.gc\.ca|canada\.ca|facebook\.|twitter\.|x\.com/|linkedin\.|instagram\.|youtube\.|mailto:", re.I)
POSTING_ID = re.compile(r"/jobsearch/jobposting/(\d+)")

HOWTO_JS = r"""
(() => {
  const box = document.querySelector('#howtoapply, #applynow, .how-to-apply') || document.querySelector('main') || document.body;
  const links = Array.from(box.querySelectorAll('a[href]')).map((a) => a.href);
  return {text: (box.innerText || '').replace(/\s+/g, ' '), links, direct: !!document.querySelector('a[href*="directapply"], #directapplybutton')
    || /apply (directly )?(on|through) job bank/i.test(document.body.innerText || ''),
    page: (document.title + '\n' + (document.body.innerText || '')).slice(0, 4000)};
})()
"""


class WafStop(Exception):
    """Job Bank showed its firewall page: the run stops and the source is blocked for today."""


class Pacer:
    """At least `gap` seconds between page loads, plus random jitter. Clock and sleep are injectable for tests."""

    def __init__(self, gap: float = MIN_GAP, jitter: float = JITTER, clock=time.monotonic, sleep=time.sleep, rand=random.random):
        self.gap, self.jitter, self.clock, self.sleep, self.rand = max(gap, MIN_GAP), jitter, clock, sleep, rand
        self.last: float | None = None
        self.waited: list[float] = []

    def wait(self) -> float:
        w = 0.0
        if self.last is not None:
            w = self.last + self.gap + self.rand() * self.jitter - self.clock()
            if w > 0:
                self.sleep(w)
                self.waited.append(w)
        self.last = self.clock()
        return max(w, 0.0)


def parse_howto(text: str, links: list[str] | None = None) -> dict:
    """Employer emails and outside apply links from the revealed how-to-apply box (or raw HTML)."""
    t = text or ""
    mailto = re.findall(r"mailto:([^\"'?>\s]+)", t, re.I)
    emails = []
    for e in mailto + EMAIL_RE.findall(re.sub(r"<[^>]+>", " ", t)):
        e = e.strip().strip(".").lower()
        if e and not SKIP_EMAIL.search(e) and e not in emails:
            emails.append(e)
    hrefs = list(links or []) + re.findall(r"href=[\"'](https?://[^\"']+)", t, re.I)
    out_links = []
    for h in hrefs:
        if h.startswith("mailto:"):
            m = h[7:].split("?")[0].lower()
            if m and not SKIP_EMAIL.search(m) and m not in emails:
                emails.append(m)
            continue
        if h.startswith("http") and not SKIP_LINK.search(h) and h not in out_links:
            out_links.append(h)
    return {"emails": emails, "links": out_links[:5]}


def is_blocked(page_text: str) -> str | None:
    m = WAF_RE.search(page_text or "")
    return m.group(0) if m else None


def direct_apply_url(url: str) -> str | None:
    m = POSTING_ID.search(url or "")
    host = urlparse(url).netloc or "www.jobbank.gc.ca"
    return f"https://{host}/jobsearch/directapply/{m.group(1)}" if m else None


def _show_howto(tab, sleep) -> None:
    from . import guard
    d = tab.describe("#applynowbutton")
    if not d or not d.get("w"):
        return
    guard.refuse_if_final(d.get("text") or "")  # "Show how to apply" only reveals text
    if not re.search(r"how to apply", d.get("text") or "", re.I):
        return
    tab.mouse(d["x"], d["y"])
    sleep(1.5)


def stage(tab, items: list[dict], answers: dict, pacer: Pacer | None = None, sleep=time.sleep, fill_tab=None) -> list[dict]:
    """Visit each Job Bank posting politely. Returns one result per item reached:
    {id, verdict, reasons, emails, links, direct, apply_route?}. Raises nothing: a firewall page ends the list."""
    pacer = pacer or Pacer(sleep=sleep)
    out, staged_direct = [], False
    for it in items:
        url = it.get("url") or it.get("apply_url") or ""
        res = {"id": it.get("id"), "company": it.get("company"), "title": it.get("title"), "url": url, "route": "jobbank",
               "emails": [], "links": [], "direct": False, "notes": []}
        try:
            pacer.wait()
            tab.goto(url, wait=30)
            info = tab.eval(HOWTO_JS) or {}
            hit = is_blocked(info.get("page", ""))
            if hit:
                raise WafStop(hit)
            if not info.get("direct"):
                pacer.wait()
                _show_howto(tab, sleep)
                info = tab.eval(HOWTO_JS) or info
                hit = is_blocked(info.get("page", ""))
                if hit:
                    raise WafStop(hit)
            h = parse_howto(info.get("text", ""), info.get("links"))
            res.update(emails=h["emails"], links=h["links"], direct=bool(info.get("direct")))
            if res["direct"]:
                if staged_direct:
                    res.update(verdict="Waiting", reasons=["Job Bank stages one Direct Apply at a time: submit the open one, then run fill jobbank again"])
                else:
                    da = direct_apply_url(url)
                    pacer.wait()
                    tab.goto(da or url, wait=30)
                    if is_blocked((tab.eval("document.body.innerText") or "")[:4000]):
                        raise WafStop("firewall page on Direct Apply")
                    r = (fill_tab or _fill)(tab, {**it, "apply_url": da or url}, answers)
                    staged_direct = True
                    res.update(verdict="Needs you" if r.get("verdict") != "Blocked" else "Blocked", tab=tab.target_id,
                               reasons=(r.get("reasons") or []) + ["the 'share my email with the employer' box and Submit are yours"])
            elif res["emails"]:
                res.update(verdict="Needs you", apply_route="mailto:" + res["emails"][0],
                           reasons=[f"apply by email to {res['emails'][0]}: run `fill kit {it.get('id')}` for the draft; you send it"])
            elif res["links"]:
                res.update(verdict="Needs you", apply_route=res["links"][0],
                           reasons=[f"apply on the employer's site: {res['links'][0]}"])
            else:
                res.update(verdict="Needs you", reasons=["no email or link in 'How to apply': read the posting (phone, in person or mail)"])
        except WafStop as e:
            res.update(verdict="Blocked", reasons=[f"Job Bank firewall page ({e}): stopped the run; Job Bank is not retried today"])
            out.append(res)
            break
        except Exception as e:  # noqa: BLE001  (one bad posting never stops the polite run)
            res.update(verdict="Needs you", reasons=[f"could not read the posting: {str(e)[:120]}"])
        out.append(res)
    return out


def _fill(tab, item: dict, answers: dict) -> dict:
    from . import engine, quirks
    return engine.fill_tab(tab, item, answers, quirks.for_url(item.get("apply_url"), "jobbank"), max_steps=1)
