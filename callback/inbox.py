"""Read job email (level L3): confirmations, replies, login codes. Read-only, never sends or changes mail.

Sources (`callback connect email` sets one up; sign-ins are in the computer's password store, see keystore.py):
- imap: any provider, opened read-only (EXAMINE, BODY.PEEK: nothing is marked read, moved or deleted), with an app password.
- gmail: the Gmail API with the person's own Google sign-in, scope gmail.readonly.
- outlook: Microsoft Graph with the person's own Microsoft sign-in, permission Mail.Read.
- files: .eml or .json files in me/inbox/, for people who forward mail, and for mail that the AI tool's own connector read
  in the chat (`callback inbox --add <file.json>`).
Environment variables (CALLBACK_IMAP_USER, _PASSWORD, _HOST, CALLBACK_GMAIL_TOKEN) still work and come first.
Kinds are decided by rules in mailsort.py. An email can never do more than change its own row in the tracker.

classify_detail(msg) -> {kind, why}; kinds: confirmation, interview, request, assessment, offer, rejection,
    auto_reply, otp, recruiter, job_ad, other.
classify(msg) -> the same, with request and auto_reply folded into "other" (older callers).
match_detail(msg, rows) -> {row, why, evidence} or None. A row is matched only with clear evidence: the
    sender's own domain, an ATS sender whose display name names the employer, or the employer named in the
    subject together with application words. Ordinary-word employer names need the domain.
sync(messages, tracker) -> results; confirmations make a row `confirmed` with the email as proof, replies
    update reply_at/reply_kind and move status only forward, each message is applied once.
"""
from __future__ import annotations

import email
import imaplib
import json
import os
import re
import ssl
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from email.header import decode_header, make_header
from email.utils import parseaddr, parsedate_to_datetime
from pathlib import Path

from . import paths
from .dedupe import norm_company, norm_title

# ---------------------------------------------------------------- sorting

from . import mailsort  # noqa: E402  (the rules that decide what kind of email it is)

KINDS = ["otp", "auto_reply", "rejection", "offer", "interview", "assessment", "request", "confirmation", "recruiter", "job_ad", "other"]
LEGACY = {"request": "other", "auto_reply": "other", "job_ad": "other"}
# What a reply must say before it moves the status of an application.
STRICT = {"interview": mailsort.INTERVIEW, "rejection": mailsort.REJECT, "offer": mailsort.OFFER}
EMPLOYER_KINDS = ("offer", "interview", "request", "assessment", "rejection", "confirmation")

REPLY_ACTIONS = {
    "offer": "Thank them, ask for it in writing, and say when you will reply. Run /offer before saying yes.",
    "interview": "Answer within a day with two or three times that work; confirm the format and who you will meet.",
    "request": "They asked you for something. Send it within a day, or say when you will.",
    "assessment": "Note the deadline in the tracker; block time to do it; ask for any accommodation you need.",
    "recruiter": "Ask for the employer, pay range and location before sharing a resume.",
    "rejection": "Optional: a two-line thank-you asking to be kept in mind. The row is marked rejected.",
    "confirmation": "Nothing to do: the row is now confirmed, with this email as proof.",
    "auto_reply": "Nothing to do: it is an automatic reply.",
    "otp": "Use the code on the page you opened; never send it to anyone.",
    "job_ad": "Nothing to do: an advert or a job alert, not a reply.",
    "other": "Read it yourself; Callback is not sure what it is.",
}
SORT_ORDER = ["offer", "interview", "request", "assessment", "recruiter", "rejection", "confirmation", "auto_reply", "otp", "other", "job_ad"]

OTP_RE = re.compile(r"(?<![\w-])(\d{6}|\d{4}|\d{8}|[A-Z0-9]{3}-[A-Z0-9]{3})(?![\w-])")


def _dec(v) -> str:
    try:
        return str(make_header(decode_header(v or "")))
    except Exception:  # noqa: BLE001
        return v or ""


def _strip_html(html: str) -> str:
    try:
        from .sources.base import strip_html
        return strip_html(html)
    except Exception:  # noqa: BLE001
        text = re.sub(r"(?is)<(script|style).*?</\1>", " ", html)
        return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", text)).strip()


def parse_message(raw: bytes) -> dict:
    m = email.message_from_bytes(raw)
    body = html_body = ""
    for p in (m.walk() if m.is_multipart() else [m]):
        if p.is_multipart() or p.get_content_disposition() == "attachment":
            continue
        try:
            payload = p.get_payload(decode=True) or b""
            text = payload.decode(p.get_content_charset() or "utf-8", errors="replace")
        except Exception:  # noqa: BLE001
            continue
        ctype = p.get_content_type()
        if ctype == "text/plain" and not body:
            body = text
        elif ctype == "text/html" and not html_body:
            html_body = text
    if not body and html_body:
        body = _strip_html(html_body)
    try:
        when = parsedate_to_datetime(m.get("Date")).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except Exception:  # noqa: BLE001
        when = ""
    name, addr = parseaddr(_dec(m.get("From")))
    auto = (m.get("Auto-Submitted") or "").lower()
    checked = str((m.get_all("Authentication-Results") or [""])[0]).lower()  # the first one is from the person's own provider
    return {"id": (m.get("Message-ID") or "").strip(), "from_name": name, "from": addr.lower(), "subject": _dec(m.get("Subject")),
            "date": when, "body": body[:20000], "auto_submitted": auto not in ("", "no"),
            "list_id": bool(m.get("List-Id") or m.get("List-Unsubscribe")), "auth_fail": "dmarc=fail" in checked}


def msg_key(msg: dict) -> str:
    return msg.get("id") or f"{msg.get('from', '')}|{msg.get('subject', '')}|{msg.get('date', '')}"


def classify_detail(msg: dict) -> dict:
    """{kind, why, caution}: why is the phrase that decided it (empty for other)."""
    return mailsort.detail(msg, ATS_SENDER_DOMAINS)


def classify(msg: dict) -> str:
    k = classify_detail(msg)["kind"]
    return LEGACY.get(k, k)


def otp_code(msg: dict) -> str | None:
    blob = f"{msg.get('subject', '')}\n{msg.get('body', '')}"
    m = re.search(r"(?:code|passcode|pin)\b[^\d\n]{0,40}(\d{4,8})\b", blob, re.I) or OTP_RE.search(blob)
    return m.group(1) if m else None


def recent_codes(messages: list[dict], within_minutes: int = 15, sender_hint: str = "", now: datetime | None = None) -> list[dict]:
    """Login codes from the last few minutes, newest first. For a form the person approved, while it is open."""
    now = now or datetime.now(timezone.utc)
    out = []
    for m in messages:
        if classify_detail(m)["kind"] != "otp":
            continue
        if sender_hint and sender_hint.lower() not in f"{m.get('from', '')} {m.get('from_name', '')}".lower():
            continue
        try:
            at = datetime.fromisoformat((m.get("date") or "").replace("Z", "+00:00"))
        except ValueError:
            continue
        if now - at <= timedelta(minutes=within_minutes):
            code = otp_code(m)
            if code:
                out.append({"code": code, "from": m.get("from"), "date": m.get("date"), "subject": m.get("subject")})
    return sorted(out, key=lambda x: x["date"], reverse=True)


def sort_replies(messages: list[dict]) -> list[dict]:
    out = []
    for m in messages:
        d = classify_detail(m)
        out.append({**m, "kind": d["kind"], "why": d["why"], "action": REPLY_ACTIONS[d["kind"]]})
    return sorted(out, key=lambda m: SORT_ORDER.index(m["kind"]))


# ---------------------------------------------------------------- matching

ATS_SENDER_DOMAINS = (
    "greenhouse.io", "greenhouse-mail.io", "ashbyhq.com", "lever.co", "myworkday.com", "workday.com", "smartrecruiters.com",
    "bamboohr.com", "workablemail.com", "workable.com", "dayforcehcm.com", "jobvite.com", "icims.com", "pinpointhq.com",
    "rippling.com", "jazzhr.com", "applytojob.com", "breezy.hr", "recruitee.com", "teamtailor.com", "teamtailor-mail.com",
    "taleo.net", "oracle.com", "oraclecloud.com", "successfactors.com", "successfactors.eu", "sap.com", "adp.com",
    "ultipro.com", "ukg.com", "paycomonline.net", "paycom.com", "paylocity.com", "paycor.com", "clearcompany.com",
    "jobbank.gc.ca", "indeed.com", "indeedemail.com", "linkedin.com", "ziprecruiter.com", "glassdoor.com", "hirebridge.com",
    "neogov.com", "governmentjobs.com", "schooljobs.com", "workforcenow.adp.com", "csod.com", "cornerstoneondemand.com",
    "recruiterbox.com", "freshteam.com", "personio.de", "personio.com", "hibob.com", "zohorecruit.com", "catsone.com",
)
ATS_SENDERS = "|".join(re.escape(d.split(".")[0]) for d in ATS_SENDER_DOMAINS)  # loose sender test, kept for older callers
# Employer names that are ordinary words: only the sender's domain counts for these.
COMMON_WORD_COMPANIES = {
    "later", "float", "notion", "ramp", "linear", "article", "motive", "replay", "thrive", "bloom", "toast", "mercury",
    "stack", "concert", "honeycomb", "target", "gap", "apple", "shell", "indeed", "square", "block", "amazon", "orange",
    "sun", "summit", "pioneer", "harmony", "bright", "apex", "unity", "loop", "fresh", "core", "spark", "united", "global",
    "national", "general", "first", "best", "home", "care", "health", "life", "public", "service", "services",
}
APP_WORDS_RE = re.compile(r"\b(application|applied|applying|interview|position|role|candidacy|candidate|opportunity|job|posting|"
                          r"vacancy|requisition|shift)\b", re.I)
_TITLE_STOP = {"and", "of", "the", "for", "with", "to", "in", "a", "an", "senior", "junior", "lead", "i", "ii", "iii"}
_ALLOWED_PREV = {"", "found", "packed", "ready", "needs_you", "blocked", "submitted", "outside_area"}  # statuses a confirmation may move


def _root(domain: str) -> str:
    parts = [p for p in domain.lower().split(".") if p]
    if len(parts) >= 3 and parts[-2] in ("co", "com", "org", "net", "gc", "gov", "ac", "edu", "nhs") and len(parts[-1]) == 2:
        return parts[-3]
    return parts[-2] if len(parts) >= 2 else (parts[0] if parts else "")


def _regdomain(domain: str) -> str:
    """Registrable domain: jobs.acme.co.uk -> acme.co.uk, mail.acme.com -> acme.com."""
    parts = [p for p in domain.lower().split(".") if p]
    if len(parts) >= 3 and parts[-2] in ("co", "com", "org", "net", "gc", "gov", "ac", "edu", "nhs") and len(parts[-1]) == 2:
        return ".".join(parts[-3:])
    return ".".join(parts[-2:])


def _host(url: str) -> str:
    return re.sub(r"^https?://", "", (url or "").lower()).split("/")[0].split(":")[0]


def is_ats_domain(domain: str) -> bool:
    return any(domain == d or domain.endswith("." + d) for d in ATS_SENDER_DOMAINS)


def _words(s: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).split())


def _word_in(needle: str, hay: str) -> bool:
    return bool(needle) and re.search(r"(?<![a-z0-9])" + re.escape(needle) + r"(?![a-z0-9])", hay) is not None


def company_evidence(msg: dict, row: dict) -> tuple[str, str] | None:
    """(why, evidence) when this message is clearly about row's employer, else None."""
    co = norm_company(row.get("company", ""))
    slug = co.replace(" ", "")
    if len(slug) < 3:
        return None
    addr = (msg.get("from") or "").lower()
    domain = addr.split("@")[-1] if "@" in addr else ""
    ats = is_ats_domain(domain) if domain else False
    if domain and not ats:
        root = _root(domain)
        if root and (root == slug or (len(root) >= 4 and len(slug) >= 4 and (slug.startswith(root) or root.startswith(slug)))):
            return "domain", f"sender domain {domain}"
        host = _host(row.get("url") or row.get("apply_route") or "")
        if host and not is_ats_domain(host) and _regdomain(host) == _regdomain(domain):
            return "domain", f"sender domain {domain} matches the posting site"
    if co in COMMON_WORD_COMPANIES or slug in COMMON_WORD_COMPANIES:
        return None
    text = f"{msg.get('subject', '')} {(msg.get('body') or '')[:3000]}"
    if ats and _word_in(co, _words(msg.get("from_name", ""))) and APP_WORDS_RE.search(text):
        return "ats_name", f"{domain} sender named {msg.get('from_name')}"
    if _word_in(co, _words(msg.get("subject", ""))) and APP_WORDS_RE.search(text):
        return "subject", "employer named in the subject"
    if _word_in(co, _words(msg.get("from_name", ""))) and APP_WORDS_RE.search(text):
        return "sender_name", f"sender named {msg.get('from_name')}"
    if (ats or not domain) and _word_in(co, _words((msg.get("body") or "")[:3000])) and re.search(
            r"\b(applied|applying|your application|application for)\b", text, re.I):
        return "body", "employer named in the body next to an application phrase"
    return None


def _title_overlap(row: dict, msg: dict) -> int:
    words = set(_words(f"{msg.get('subject', '')} {(msg.get('body') or '')[:2000]}").split())
    tw = set(norm_title(row.get("title", "")).split()) - _TITLE_STOP
    return len(tw & words)


def match_detail(msg: dict, rows: list[dict]) -> dict | None:
    hits = []
    for r in rows:
        ev = company_evidence(msg, r)
        if ev:
            hits.append((r, ev))
    if not hits:
        return None
    rank = {"domain": 3, "ats_name": 2, "subject": 2, "sender_name": 1, "body": 0}

    def key(h):
        r, (why, _) = h
        applied = 1 if r.get("status") in ("submitted", "confirmed", "interview", "needs_you", "ready", "packed") else 0
        return (_title_overlap(r, msg), rank[why], applied, r.get("submitted_at") or "", r.get("id") or "")

    hits.sort(key=key, reverse=True)
    if len(hits) > 1 and key(hits[0])[:3] == key(hits[1])[:3] and hits[0][0].get("title") != hits[1][0].get("title"):
        return None  # two roles at the same employer and nothing tells them apart: leave it for the person
    r, (why, evidence) = hits[0]
    overlap = _title_overlap(r, msg)
    if overlap:
        evidence += f"; {overlap} title word(s) match"
    return {"row": r, "why": why, "evidence": evidence}


def match(msg: dict, rows: list[dict]) -> dict | None:
    """Best tracker row for this email, or None when unsure."""
    d = match_detail(msg, rows)
    return d["row"] if d else None


# ---------------------------------------------------------------- dates

def add_business_days(start: date, days: int) -> date:
    d, n = start, 0
    while n < days:
        d += timedelta(days=1)
        if d.weekday() < 5:
            n += 1
    return d


def follow_up_date(start: str | date, days: int = 7, business: bool = True) -> str:
    """ISO date `days` after start (business days by default, so a Friday application is not chased on a Saturday)."""
    if isinstance(start, str):
        try:
            start = datetime.fromisoformat(start[:10]).date()
        except ValueError:
            start = date.today()
    return (add_business_days(start, days) if business else start + timedelta(days=days)).isoformat()


# ---------------------------------------------------------------- fetching

PROVIDERS = {
    "gmail.com": "imap.gmail.com", "googlemail.com": "imap.gmail.com",
    "outlook.com": "outlook.office365.com", "hotmail.com": "outlook.office365.com", "live.com": "outlook.office365.com",
    "msn.com": "outlook.office365.com", "yahoo.com": "imap.mail.yahoo.com", "ymail.com": "imap.mail.yahoo.com",
    "me.com": "imap.mail.me.com", "mac.com": "imap.mail.me.com",
    "aol.com": "imap.aol.com", "fastmail.com": "imap.fastmail.com", "zoho.com": "imap.zoho.com",
    "gmx.com": "imap.gmx.com", "gmx.net": "imap.gmx.net", "proton.me": "127.0.0.1", "protonmail.com": "127.0.0.1",
}


def imap_host_for(address: str) -> str | None:
    dom = (address or "").rsplit("@", 1)[-1].lower()
    return PROVIDERS.get(dom)


def secret(name: str) -> str | None:
    """Environment first, then the computer's password store. Never logged."""
    from . import keystore
    return keystore.get(name)


def _settings() -> dict:
    """What `callback connect email` wrote down: address, server and route. Never a password."""
    try:
        got = json.loads(paths.me("connect.json").read_text(encoding="utf-8")).get("email")
        return got if isinstance(got, dict) else {}
    except (OSError, ValueError, AttributeError):
        return {}


def from_json(f: Path) -> list[dict]:
    """Messages that the AI tool's own mail connector read in the chat: a list of {from, from_name, subject, date, body, id}."""
    data = json.loads(f.read_text(encoding="utf-8"))
    out = []
    for x in data if isinstance(data, list) else data.get("messages") or []:
        if not isinstance(x, dict) or not (x.get("subject") or x.get("body")):
            continue
        name, addr = parseaddr(str(x.get("from") or ""))
        try:
            d = datetime.fromisoformat(str(x.get("date") or "").replace("Z", "+00:00"))
            when = d.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        except ValueError:
            try:
                when = parsedate_to_datetime(str(x.get("date"))).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            except Exception:  # noqa: BLE001
                when = ""
        body = str(x.get("body") or "")
        out.append({"id": str(x.get("id") or "")[:300], "from_name": str(x.get("from_name") or name)[:200], "from": addr.lower()[:200],
                    "subject": str(x.get("subject") or "")[:500], "date": when, "body": (_strip_html(body) if "<html" in body.lower() else body)[:20000],
                    "auto_submitted": False, "list_id": bool(x.get("bulk")), "auth_fail": False, "via": "chat"})
    return out


def from_eml_dir(folder: Path) -> list[dict]:
    if not folder.is_dir():
        return []
    out = [parse_message(p.read_bytes()) for p in sorted(folder.glob("*.eml"))]
    for p in sorted(folder.glob("*.json")):
        try:
            out += from_json(p)
        except (ValueError, OSError):
            continue
    return out


def _this_computer(host: str) -> bool:
    return host in ("127.0.0.1", "localhost", "::1")


def open_imap(host: str, port: int, timeout: int = 60):
    """A checked, encrypted connection. Only a mail program on this same computer (Proton Bridge) may use its own certificate."""
    if _this_computer(host) and port != 993:
        m = imaplib.IMAP4(host, port, timeout=timeout)
        if "STARTTLS" in m.capabilities:
            loose = ssl.create_default_context()
            loose.check_hostname, loose.verify_mode = False, ssl.CERT_NONE
            m.starttls(ssl_context=loose)
        return m
    if port == 993:
        return imaplib.IMAP4_SSL(host, port, ssl_context=ssl.create_default_context(), timeout=timeout)
    m = imaplib.IMAP4(host, port, timeout=timeout)
    m.starttls(ssl_context=ssl.create_default_context())
    return m


def _imap_day(d: datetime) -> str:
    """IMAP wants English month names whatever language the computer speaks."""
    return f"{d.day:02d}-{('Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec')[d.month - 1]}-{d.year}"


def from_imap(days: int = 14, folder: str = "INBOX", limit: int = 300, imap_factory=None) -> list[dict]:
    st = _settings() if not os.environ.get("CALLBACK_IMAP_USER") else {}
    user, pw = os.environ.get("CALLBACK_IMAP_USER") or st.get("address") or secret("CALLBACK_IMAP_USER"), secret("CALLBACK_IMAP_PASSWORD")
    host = os.environ.get("CALLBACK_IMAP_HOST") or st.get("host") or secret("CALLBACK_IMAP_HOST") or imap_host_for(user or "")
    if not (host and user and pw):
        raise RuntimeError("IMAP is not set up: Callback has no sign-in for your email. Run: callback connect email")
    port = int(os.environ.get("CALLBACK_IMAP_PORT") or st.get("port") or (1143 if host == "127.0.0.1" else 993))
    since = _imap_day(datetime.now() - timedelta(days=days))
    try:
        m = imap_factory(host, port) if imap_factory else open_imap(host, port)
    except ssl.SSLError as e:
        raise RuntimeError(f"{host} did not show a valid certificate, so Callback did not sign in.") from e
    except (OSError, imaplib.IMAP4.error) as e:
        raise RuntimeError(f"Could not reach the mail server {host}.") from e
    try:
        try:
            m.login(user, pw)
        except imaplib.IMAP4.error as e:
            raise RuntimeError("IMAP sign-in failed. Most providers need an app password, not your normal password. Changing your "
                               "main password also ends app passwords. To set it up again: callback connect email") from e
        typ, _ = m.select(folder, readonly=True)  # EXAMINE: nothing is marked read or changed
        if typ != "OK":
            raise RuntimeError(f"Could not open the folder {folder!r} read-only.")
        typ, data = m.search(None, "SINCE", since)
        ids = (data[0] or b"").split()[-limit:] if data else []
        out = []
        for i in ids:
            typ, msg = m.fetch(i, "(BODY.PEEK[]<0.300000>)")
            for part in msg or []:
                if isinstance(part, tuple) and len(part) > 1:
                    out.append(parse_message(part[1]))
                    break
        return out
    finally:
        try:
            m.logout()
        except Exception:  # noqa: BLE001
            pass


def _gmail_get(url: str, token: str, opener=None) -> dict:
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}", "User-Agent": "callback-inbox"})
    try:
        with (opener or urllib.request.urlopen)(req, timeout=30) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        if e.code == 401:
            raise RuntimeError("Gmail said the token is not valid or has expired. Sign in again: callback connect email") from e
        if e.code in (403, 429):
            raise RuntimeError(f"Gmail refused the request ({e.code}). Stopped; try again later.") from e
        raise


def from_gmail(days: int = 14, limit: int = 200, query: str = "", opener=None) -> list[dict]:
    tok = secret("CALLBACK_GMAIL_TOKEN")
    if not tok and _settings().get("route") == "google":
        from . import oauth
        tok = oauth.access_token("google", _settings())
    if not tok:
        raise RuntimeError("Gmail API is not set up: Callback has no sign-in for your Gmail. Run: callback connect email")
    import base64
    q = urllib.parse.quote(f"newer_than:{days}d {query}".strip())
    base = "https://gmail.googleapis.com/gmail/v1/users/me/messages"
    ids = _gmail_get(f"{base}?q={q}&maxResults={int(limit)}", tok, opener).get("messages", [])
    out = []
    for it in ids[:limit]:
        raw = _gmail_get(f"{base}/{urllib.parse.quote(it['id'])}?format=raw", tok, opener).get("raw", "")
        out.append(parse_message(base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4))))
    return out


def from_outlook(days: int = 14, limit: int = 200, opener=None) -> list[dict]:
    """Microsoft Graph, permission Mail.Read: it cannot change or send anything."""
    from . import oauth
    tok = oauth.access_token("microsoft", _settings())
    since = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")
    base = "https://graph.microsoft.com/v1.0/me/messages"
    q = urllib.parse.urlencode({"$filter": f"receivedDateTime ge {since}", "$orderby": "receivedDateTime desc", "$select": "id",
                                "$top": min(limit, 100)})
    url, ids, out = f"{base}?{q}", [], []
    try:
        while url and len(ids) < limit:
            page = _gmail_get(url, tok, opener)
            ids += [x["id"] for x in page.get("value") or []]
            url = page.get("@odata.nextLink") or ""
            if not url.startswith("https://graph.microsoft.com/"):
                break
        for i in ids[:limit]:
            req = urllib.request.Request(f"{base}/{urllib.parse.quote(i, safe='')}/$value", headers={"Authorization": f"Bearer {tok}"})
            with (opener or urllib.request.urlopen)(req, timeout=30) as r:
                out.append(parse_message(r.read(300000)))
    except RuntimeError as e:
        raise RuntimeError(str(e).replace("Gmail", "Microsoft")) from e
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"Microsoft refused the request ({e.code}). Stopped; try again later.") from e
    return out


# ---------------------------------------------------------------- tracker sync

_STATUS_RANK = {"": 0, "found": 0, "packed": 1, "ready": 2, "needs_you": 2, "blocked": 2, "submitted": 3, "confirmed": 4,
                "interview": 5, "offer": 6}
_TERMINAL = {"rejected", "withdrawn", "closed"}


def _state_path() -> Path:
    return paths.me("runs", "inbox-seen.json")


def _load_seen(p: Path) -> set:
    try:
        return set(json.loads(p.read_text()))
    except Exception:  # noqa: BLE001
        return set()


def plan_update(row: dict, msg: dict, kind: str, follow_days: int = 7, caution: str = "", sure: bool = True) -> dict:
    """The tracker changes for one matched message. Status only moves forward, and only on clear language.
    caution: a reason to distrust the email; then nothing moves and the person is asked to look.
    sure: the sender's address belongs to the employer or to an application system. An offer needs that."""
    if caution:
        return {"needs_you": f"check an email that says it is from this employer: {caution}"} if kind in EMPLOYER_KINDS else {}
    status = row.get("status") or ""
    day = (msg.get("date") or datetime.now(timezone.utc).strftime("%Y-%m-%d"))[:10]
    proof = f"email {day} from {msg.get('from', '')}: {(msg.get('subject') or '')[:100]}"
    if msg.get("id"):
        proof += f" [{msg['id'][:120]}]"
    text = f"{msg.get('subject', '')} {(msg.get('body') or '')[:4000]}"
    sets: dict = {}
    if kind == "confirmation":
        if status in _ALLOWED_PREV:
            sets.update(status="confirmed", evidence_kind="email", evidence_ref=proof,
                        submitted_at=row.get("submitted_at") or msg.get("date", ""))
        elif row.get("verified") != "yes" and status not in _TERMINAL:
            sets.update(verified="yes", evidence_kind="email", evidence_ref=row.get("evidence_ref") or proof)
        if not row.get("follow_up_at") and status not in _TERMINAL and "status" in sets:
            sets["follow_up_at"] = follow_up_date(row.get("submitted_at") or day, follow_days)
        return sets
    if kind in ("other", "otp", "auto_reply", "recruiter", "job_ad"):
        return sets
    sets.update(reply_at=msg.get("date", ""), reply_kind=kind)
    if kind == "rejection":
        if status not in _TERMINAL and status != "offer" and STRICT["rejection"].search(text):
            sets.update(status="rejected", follow_up_at="")
    elif kind in ("interview", "assessment"):
        if status not in _TERMINAL and _STATUS_RANK.get(status, 0) < 5 and (kind == "assessment" or STRICT["interview"].search(text)):
            sets["status"] = "interview"
        sets["follow_up_at"] = follow_up_date(day, 1)
        sets["needs_you"] = f"reply to the {kind} email ({(msg.get('subject') or '')[:60]})"
    elif kind == "offer":
        if status not in _TERMINAL and sure and STRICT["offer"].search(text):
            sets["status"] = "offer"
        sets["needs_you"] = ("offer received: run /offer before you answer" if sure else
                             "an email says you have an offer, but its address is not the employer's own: check it before you answer")
    elif kind == "request":
        sets["follow_up_at"] = follow_up_date(day, 1)
        sets["needs_you"] = f"employer asked for something ({(msg.get('subject') or '')[:60]})"
    if sets.get("status") and status in ("", "found", "packed", "ready", "needs_you", "blocked"):
        # A reply proves the application went in; keep the email as proof if there is none yet.
        if not row.get("evidence_ref"):
            sets.update(evidence_kind="email", evidence_ref=proof)
        if not row.get("submitted_at"):
            sets["submitted_at"] = msg.get("date", "")
    return sets


SURE = ("domain", "ats_name")


def sync(messages: list[dict], tracker, follow_days: int = 7, state_path: Path | None = None) -> list[dict]:
    """Sort, match and update the tracker. Returns one result per job-related message, never one for an advert. Each message
    applies once."""
    rows = tracker.rows()
    sp = state_path or _state_path()
    seen = _load_seen(sp)
    fresh = set()
    results = []
    for msg in sorted(messages, key=lambda m: m.get("date") or ""):  # oldest first, so the last word wins
        d = classify_detail(msg)
        kind, care = d["kind"], d["caution"]
        if kind == "job_ad":
            continue
        dom = (msg.get("from") or "").split("@")[-1]
        m = match_detail(msg, rows)
        if kind == "other" and not m and not is_ats_domain(dom):
            continue
        row = m["row"] if m else None
        key = msg_key(msg)
        res = {"kind": kind, "why": d["why"], "caution": care, "subject": msg.get("subject"), "from": msg.get("from"),
               "from_name": msg.get("from_name"), "date": msg.get("date"), "key": key,
               "id": row.get("id") if row else None, "company": row.get("company") if row else None,
               "title": row.get("title") if row else None, "sure": bool(m and m["why"] in SURE), "new": key not in seen,
               "match": m["evidence"] if m else "", "action": f"Take care: {care}." if care else REPLY_ACTIONS[kind], "changed": {}}
        if kind == "otp":
            res["code"] = otp_code(msg)
        if row and key not in seen:
            sets = plan_update(row, msg, kind, follow_days, care, res["sure"])
            if sets:
                try:
                    updated = tracker.update(row["id"], **sets)
                    row.update(updated or sets)
                    res["changed"] = sets
                except (ValueError, KeyError) as e:
                    res["error"] = str(e)
            if kind not in ("otp",):
                try:
                    tracker.event(row["id"], f"email_{'caution' if care else kind}", json.dumps(
                        {"message": key[:200], "subject": (msg.get("subject") or "")[:150], "match": m["evidence"]})[:400])
                except Exception:  # noqa: BLE001
                    pass
        fresh.add(key)
        results.append(res)
    if fresh - seen:
        sp.parent.mkdir(parents=True, exist_ok=True)
        sp.write_text(json.dumps((list(seen - fresh) + sorted(fresh))[-5000:]), encoding="utf-8")
    return results


# ---------------------------------------------------------------- one sweep: read, sort, update, remember

SOURCES = ("files", "imap", "gmail", "outlook")
KEEP_DAYS = 60
WHEN = re.compile(r"\b(mon|tues?|wed(nes)?|thu(rs)?|fri|sat(ur)?|sun)(day)?\b|\b(jan|feb|mar|apr|may|jun|jul|aug|sept?|oct|nov|dec)[a-z]*\.? \d{1,2}\b|"
                  r"\b\d{1,2} (jan|feb|mar|apr|may|jun|jul|aug|sept?|oct|nov|dec)[a-z]*\b|\b\d{1,2}(:\d\d)? ?(am|pm|a\.m\.|p\.m\.)|\b(today|tomorrow|deadline|within \d+ (days|hours))\b", re.I)


def quote(text: str, limit: int = 160) -> str:
    """Words from an email, made harmless for a briefing: one line, no links, no addresses, no markup."""
    t = re.sub(r"https?://\S+|www\.\S+", "(link)", text or "")
    t = re.sub(r"\S+@\S+", "(address)", t)
    t = re.sub(r"[\u200b-\u200f\u202a-\u202e\u2060-\u2069\ufeff]", "", t)
    t = " ".join(re.sub(r"[`*_#<>|\[\]{}\\]", " ", t).split())
    return t[:limit].rsplit(" ", 1)[0] + "..." if len(t) > limit else t


def when_lines(body: str, n: int = 2) -> list[str]:
    """The sentences that hold a day, date or time, in the sender's own words."""
    parts = re.split(r"(?<=[.!?])\s+|\n+", (body or "")[:4000])
    return [quote(p) for p in parts if WHEN.search(p) and len(p.split()) > 2][:n]


def mail_path() -> Path:
    return paths.me("runs", "mail.json")


def saved_mail() -> list[dict]:
    try:
        got = json.loads(mail_path().read_text(encoding="utf-8"))
        return got if isinstance(got, list) else []
    except (OSError, ValueError):
        return []


def remember(results: list[dict], messages: list[dict]) -> None:
    """Keep job email only (never codes, adverts or private mail) for the briefing and the drafts."""
    body = {msg_key(m): m.get("body") or "" for m in messages}
    keep = {x["key"]: x for x in saved_mail() if isinstance(x, dict) and x.get("key")}
    now = datetime.now().isoformat(timespec="seconds")
    for r in results:
        if r["kind"] == "otp" or (r["kind"] == "other" and not r.get("id")):
            continue
        old = keep.get(r["key"], {})
        text = "" if r.get("caution") else body.get(r["key"], "")[:3000]
        keep[r["key"]] = {**{k: r.get(k) for k in ("key", "kind", "why", "caution", "subject", "from", "from_name", "date", "id", "company", "title", "sure", "match")},
                          "changed": r.get("changed") or old.get("changed") or {}, "seen_at": old.get("seen_at") or now, "text": text,
                          "when": [] if r.get("caution") else when_lines(text)}
    limit = (datetime.now(timezone.utc) - timedelta(days=KEEP_DAYS)).strftime("%Y-%m-%d")
    rows = sorted((x for x in keep.values() if (x.get("date") or now) >= limit), key=lambda x: x.get("date") or "")
    mail_path().parent.mkdir(parents=True, exist_ok=True)
    paths.write_whole(mail_path(), json.dumps(rows[-400:], indent=1, ensure_ascii=False))


def last_read() -> dict:
    try:
        got = json.loads(paths.me("runs", "inbox-last.json").read_text(encoding="utf-8"))
        return got if isinstance(got, dict) else {}
    except (OSError, ValueError):
        return {}


def note_read(source: str, n: int, why: str = "") -> None:
    """What the last read saw. `callback next` and the briefing use it to know that replies are really watched."""
    p = paths.me("runs", "inbox-last.json")
    p.parent.mkdir(parents=True, exist_ok=True)
    now = datetime.now().isoformat(timespec="seconds")
    good = now if not why else last_read().get("last_good") or (last_read().get("at") if last_read().get("ok") else None)
    paths.write_whole(p, json.dumps({"at": now, "source": source, "messages": n, "ok": not why, "why": why[:200], "last_good": good}))


def days_to_read(default: int = 14) -> int:
    """Back to the last good read and two days more, so that a computer that was off for a week misses nothing."""
    try:
        gap = (datetime.now() - datetime.fromisoformat(str(last_read().get("last_good")))).days
    except ValueError:
        return max(default, 30)
    return min(max(gap + 2, 3), 45)


def fetch(source: str, days: int = 14, folder: str = "INBOX", query: str = "", where: Path | None = None) -> list[dict]:
    if source == "imap":
        return from_imap(days, folder=folder)
    if source == "gmail":
        return from_gmail(days, query=query)
    if source == "outlook":
        return from_outlook(days)
    return from_eml_dir(where or paths.me("inbox"))


def sweep(tracker, source: str, days: int = 14, follow_days: int = 7, folder: str = "INBOX", query: str = "",
          where: Path | None = None) -> tuple[list[dict], list[dict]]:
    """(messages, results). Raises RuntimeError with plain words when the mail cannot be read."""
    try:
        msgs = fetch(source, days, folder, query, where)
    except RuntimeError as e:
        note_read(source, 0, str(e))
        raise
    res = sync(msgs, tracker, follow_days=follow_days)
    remember(res, msgs)
    note_read(source, len(msgs))
    return msgs, res


def confirmed_summary(results: list[dict]) -> dict:
    """Counts for the digest: confirmed, interviews, requests, offers, rejections, unmatched."""
    c = {"confirmed": 0, "interview": 0, "request": 0, "offer": 0, "rejection": 0, "assessment": 0, "unmatched": 0}
    for r in results:
        if not r.get("id") and r["kind"] not in ("otp", "auto_reply", "job_ad"):
            c["unmatched"] += 1
        if r.get("changed", {}).get("status") == "confirmed":
            c["confirmed"] += 1
        elif r["kind"] in c and r.get("id"):
            c[r["kind"]] += 1
    return c
