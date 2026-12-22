"""One way to write pay, whatever the job site wrote.

    show("USD 169000.0-229000.0 yearly", "US")   ->  $169,000 to $229,000 a year
    show("is $140K-$170K")                       ->  $140,000 to $170,000 a year
    of(job)                                      ->  the same, from a job row's text or its pay_min and pay_max

A sign alone ($) means the money of the job's own country, or that the posting did not say which dollar. Any other
currency is named (US$, CA$, INR). Amounts are never changed from hourly to yearly here. Text with no amount in it is
kept as it is. Writing an already tidy text again gives the same text.
"""
from __future__ import annotations

import re

HOME = {"US": "USD", "CA": "CAD", "GB": "GBP", "UK": "GBP", "AU": "AUD", "NZ": "NZD", "IE": "EUR", "DE": "EUR", "FR": "EUR", "ES": "EUR",
        "IT": "EUR", "NL": "EUR", "BE": "EUR", "AT": "EUR", "PT": "EUR", "FI": "EUR"}
SIGNS = {"USD": "US$", "CAD": "CA$", "AUD": "A$", "NZD": "NZ$", "SGD": "S$", "HKD": "HK$", "GBP": "£", "EUR": "€"}
DOLLARS = ("USD", "CAD", "AUD", "NZD", "SGD", "HKD")
CODES = ("USD CAD GBP EUR AUD NZD INR SGD HKD CHF SEK NOK DKK PLN CZK HUF RON JPY CNY KRW ZAR NGN KES AED SAR QAR KWD ILS TRY MXN BRL ARS "
         "CLP COP PEN PHP MYR IDR THB VND PKR BDT LKR EGP").split()
_CODE = r"\b(?:" + "|".join(CODES) + r")\b"
_CUR = rf"(?:US\$|CA\$|CAD\$|AU\$|A\$|NZ\$|HK\$|S\$|C\$|[$£€₹]|{_CODE}\s*[$£€]?)"
_NUM = r"(?:\d{1,3}(?:[,\u00a0\u202f]\d{3})+(?:\.\d{1,2})?|\d+(?:\.\d+)?)(?!\d)\s*(?:[kK]\b)?"
_NONE = r"(?:none|nan|null)"
_RANGE = re.compile(rf"(?P<c1>{_CUR})?\s*(?P<lo>{_NUM}|{_NONE})(?P<p1>\s*(?:{_CODE}|€|£))?(?P<u1>\s*(?:/|per|an?)\s*(?:hour|hr|year|yr))?"
                    rf"(?:\s*(?:-|–|—|to|and)\s*(?P<c2>{_CUR})?\s*(?P<hi>{_NUM}|{_NONE})(?P<p2>\s*(?:{_CODE}|€|£))?)?", re.I)
UNITS = [("an hour", r"hour|\bhrs?\b|/\s*h\b|\bper h\b|\bph\b"), ("a day", r"\bdaily\b|\bday\b|\bper diem\b"), ("a week", r"week"),
         ("every two weeks", r"bi-?weekly|fortnight|two weeks"), ("a month", r"month"),
         ("a year", r"year|\byrs?\b|annual|annum|\bp\.?a\.?\b|\bpa\b")]


def _num(s: str | None) -> float | None:
    s = (s or "").strip()
    if not s or not s[0].isdigit():
        return None
    k = s[-1] in "kK"
    v = float(re.sub(r"[,\s\u00a0\u202f]", "", s.rstrip("kK ")))
    return v * 1000 if k else v


def _currency(text: str) -> str | None:
    """USD, CAD ... or '$' when only a dollar sign is there, or None."""
    for code, pat in (("USD", r"US\$"), ("CAD", r"CA\$|CAD\$|(?<![A-Z])C\$"), ("AUD", r"AU\$|(?<![A-Z])A\$"), ("NZD", r"NZ\$"), ("HKD", r"HK\$"),
                      ("SGD", r"(?<![A-Z])S\$"), ("GBP", "£"), ("EUR", "€"), ("INR", "₹")):
        if re.search(pat, text):
            return code
    m = re.search(_CODE, text, re.I)
    return m.group(0).upper() if m else "$" if "$" in text else None


def _sign(cur: str | None, country: str | None) -> str:
    home = HOME.get(str(country or "").upper())
    if cur in (None, "$"):
        return "$" if cur == "$" or home in DOLLARS else {"GBP": "£", "EUR": "€"}.get(home or "", "")
    if cur in DOLLARS and cur == home:
        return "$"
    return SIGNS.get(cur) or cur + " "


def _amount(v: float) -> str:
    return f"{v:,.0f}" if v >= 1000 or v == int(v) else f"{v:,.2f}"


def _unit(text: str, top: float) -> str:
    for name, pat in [UNITS[3]] + UNITS[:3] + UNITS[4:]:
        if re.search(pat, text, re.I):
            return name
    return "an hour" if top < 300 else "a year" if top >= 10000 else ""


def write(lo: float | None, hi: float | None, cur: str | None, unit: str, country: str | None = None) -> str:
    lo, hi = lo or None, hi or None
    if lo and hi and lo > hi:
        lo, hi = hi, lo
    if not lo and not hi:
        return ""
    s = _sign(cur, country)
    body = (f"{s}{_amount(lo)}" if lo and (not hi or lo == hi) else f"{s}{_amount(lo)} to {s}{_amount(hi)}" if lo else f"up to {s}{_amount(hi)}")
    return f"{body} {unit}".strip()


def show(text, country: str | None = None) -> str:
    """The pay in one readable style."""
    t = re.sub(r"\s+", " ", str(text or "").replace("&nbsp;", " ")).strip()
    if not t:
        return ""
    if re.search(r"€|\bEUR\b", t):
        t = re.sub(r"(?<=\d)\.(?=\d{3}(?!\d))", ",", t)  # 45.000 € is forty-five thousand
    found = [m for m in _RANGE.finditer(t) if _num(m["lo"]) is not None or _num(m["hi"]) is not None]
    marked = [m for m in found if m["c1"] or m["c2"] or m["p1"] or m["p2"]]
    bare = [m for m in found if m["hi"] or re.fullmatch(r"\W*[\d.,]+\s*k?\W*(?:(?:an?|per|/)?\s*(?:hour|hourly|hr|year|yearly|yr|annual|annum|month|monthly|week|weekly|day|daily))?\W*", t, re.I)]
    m = (marked or bare or [None])[0]
    if m is None:
        if re.fullmatch(r"[\W\d]*(?:(?:none|nan|null|[A-Z]{3})[\W\d]*)+", t, re.I):  # a feed's empty amounts
            return ""
        return t if len(t) <= 40 else t[:37].rstrip() + "..."
    lo, hi = _num(m["lo"]), _num(m["hi"])
    if lo and hi and lo < 1000 <= hi and str(m["hi"]).strip()[-1] in "kK":
        lo *= 1000  # 140-170K
    near = t[max(0, m.start() - 25):m.end() + 30]
    unit = _unit(t[m.start():m.end() + 25], max(lo or 0, hi or 0)) or _unit(near, max(lo or 0, hi or 0))
    before, after = t[max(0, m.start() - 12):m.start()].lower(), t[m.end():m.end() + 2]
    out = write(lo, hi, _currency(m.group(0)) or _currency(t), unit, country)
    if out and not (lo and hi) and not out.startswith("up to"):
        out = ("up to " if re.search(r"up to\s*$|max\w*\W*$", before) else "from " if re.search(r"from\s*$|min\w*\W*$|starting at\s*$", before)
               or after.startswith("+") else "") + out
    return out + (" (estimated)" if out and "estimated" in t.lower() else "")


def of(job: dict) -> str:
    """Pay for a job row: the posted text, else its lowest and highest amounts."""
    if job.get("pay"):
        return show(job["pay"], job.get("country"))
    vals = []
    for k in ("pay_min", "pay_max"):
        try:
            vals.append(float(job.get(k) or 0) or None)
        except (TypeError, ValueError):
            vals.append(None)
    if not any(vals):
        return ""
    unit = _unit(str(job.get("pay_unit") or ""), max(v or 0 for v in vals))
    return write(vals[0], vals[1], str(job.get("currency") or "").upper() or None, unit, job.get("country"))
