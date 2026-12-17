"""Read job email (level L3): confirmations, replies, login codes. Read-only, never sends or changes mail.

Sources:
- IMAP from any provider, opened read-only (EXAMINE, BODY.PEEK: nothing is marked read, moved or deleted).
  CALLBACK_IMAP_USER and CALLBACK_IMAP_PASSWORD (an app password, kept in the person's password manager);
  CALLBACK_IMAP_HOST is optional for common providers (see PROVIDERS). The optional `keyring` package is used
  when the environment has no value. Values are never written to files or printed.
- Gmail API with an OAuth access token the person created (CALLBACK_GMAIL_TOKEN), scope gmail.readonly.
- .eml files in a folder (me/inbox/), for testing or for people who forward mail.

classify_detail(msg) -> {kind, why}; kinds: confirmation, interview, request, assessment, offer, rejection,
    auto_reply, otp, recruiter, other.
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

# Sentences like "if your background matches, we will contact you to schedule an interview" sit inside
# confirmations. They are removed before looking for interview, assessment or offer language.
CONDITIONAL_RE = re.compile(
    r"[^.!?\n]*\b(if (you|your|we|there)|should (you|your|we)|in the event|may (contact|reach)|"
    r"will (be in touch|contact you|reach out)|we('ll| will) (review|be reviewing)|"
    r"if selected|selected candidates|qualified candidates|shortlisted candidates)\b[^.!?\n]*[.!?]?", re.I)

KIND_PATTERNS = [
    ("otp", r"\b(verification|security|one[- ]time|login|sign[- ]in|access|confirmation) (code|pin)\b|"
            r"\bverify your (email|account|identity)\b|\bpasscode\b|\byour (pin|code) is\b"),
    ("auto_reply", r"\b(out of (the )?office|automatic reply|auto(matic)?[- ]?reply|autoreply|"
                   r"this (mailbox|inbox|email address) is not monitored|i am (currently )?away|"
                   r"i('m| am) on (leave|vacation|holiday)|limited access to (my )?email)\b"),
    ("rejection", r"\b(not (to )?(move|moving|proceed|proceeding) forward|unfortunately|other candidates|"
                  r"not been selected|were not selected|decided to (pursue|proceed with) other|position has been filled|"
                  r"will not be (progressing|moving|proceeding)|regret to inform|no longer under consideration|"
                  r"decided not to proceed|pursue other (applicants|candidates))\b"),
    ("offer", r"\b(offer letter|pleased to offer|extend (you )?an offer|employment offer|job offer|offer of employment)\b"),
    ("interview", r"\b(interview|phone screen|schedule (a|an|some|your) (time|call|chat|conversation|meeting)|"
                  r"availability for (a|an) (call|chat|conversation|meeting)|book a (time|slot)|calendly|"
                  r"meet with (our|the) (team|hiring manager)|would (love|like) to (meet|speak|chat) with you|intro call)\b"),
    ("assessment", r"\b(assessment|skills test|take-?home|coding challenge|hackerrank|codility|testgorilla|"
                   r"criteria corp|questionnaire to complete|case study (exercise|assignment)|typing test)\b"),
    ("request", r"\b(please (send|provide|submit|upload|complete|confirm)|could you (send|provide|share|confirm)|"
                r"we need (a|an|your|the|some)|additional (information|documents?|details)|"
                r"(copy of|provide) (your )?(references|transcripts?|certificat\w*|licen[cs]e|id)|"
                r"reference (check|details)|background check (form|consent|authorization)|"
                r"(salary|pay) expectations\?|are you (still )?(interested|available))\b"),
    ("confirmation", r"\b(thank(s| you) for (applying|your application|your interest|submitting)|"
                     r"application (was |has been )?(received|submitted)|(we('ve| have)? )?received your application|"
                     r"application confirmation|confirmation of your application|successfully (applied|submitted)|"
                     r"your application for .{1,80} (was|has been) (received|submitted))\b"),
    ("recruiter", r"\b(recruiter|talent acquisition|came across your profile|reaching out about (a|an) (role|opportunity|position)|"
                  r"staffing (agency|firm)|i have a (role|position|opportunity))\b"),
]
KINDS = [k for k, _ in KIND_PATTERNS] + ["other"]
LEGACY = {"request": "other", "auto_reply": "other"}

# Clear language needed before a reply moves status (a weak match only records reply_kind).
STRICT = {
    "interview": re.compile(r"\binterview\b|schedule (a|an|your) (call|chat|interview|conversation)|calendly\.com|phone screen", re.I),
    "rejection": re.compile(r"not (to )?(move|moving|proceed) forward|other candidates|not been selected|were not selected|"
                            r"position has been filled|regret to inform|no longer under consideration|decided not to proceed|"
                            r"pursue other", re.I),
    "offer": re.compile(r"offer letter|pleased to offer|offer of employment|extend (you )?an offer", re.I),
}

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
    "other": "Read it yourself; Callback is not sure what it is.",
}
SORT_ORDER = ["offer", "interview", "request", "assessment", "recruiter", "rejection", "confirmation", "auto_reply", "otp", "other"]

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
    return {"id": (m.get("Message-ID") or "").strip(), "from_name": name, "from": addr.lower(), "subject": _dec(m.get("Subject")),
            "date": when, "body": body[:20000], "auto_submitted": auto not in ("", "no"),
            "list_id": bool(m.get("List-Id") or m.get("List-Unsubscribe"))}


def msg_key(msg: dict) -> str:
    return msg.get("id") or f"{msg.get('from', '')}|{msg.get('subject', '')}|{msg.get('date', '')}"


def classify_detail(msg: dict) -> dict:
    """{kind, why}: why is the phrase that decided it (empty for other)."""
    subject, body = msg.get("subject", "") or "", (msg.get("body", "") or "")[:5000]
    blob = f"{subject}\n{body}"
    firm = CONDITIONAL_RE.sub(" ", blob)
    for kind, rx in KIND_PATTERNS:
        text = firm if kind in ("interview", "assessment", "offer", "request") else blob
        hit = re.search(rx, text, re.I)
        if not hit:
            continue
        if kind == "otp" and not OTP_RE.search(blob):
            continue
        if kind == "rejection" and re.search(r"\bunfortunately\b", hit.group(0), re.I):
            # "unfortunately" alone is weak: needs another rejection phrase, or no interview language at all.
            others = re.search(KIND_PATTERNS[2][1].replace("unfortunately|", ""), blob, re.I)
            if not others and re.search(KIND_PATTERNS[4][1], firm, re.I):
                continue
        if kind == "request" and re.search(KIND_PATTERNS[7][1], blob, re.I) and not re.search(r"\?", body):
            continue  # a confirmation that lists what they "need" is still a confirmation
        return {"kind": kind, "why": hit.group(0).strip()}
    if msg.get("auto_submitted") and re.search(KIND_PATTERNS[7][1], blob, re.I):
        return {"kind": "confirmation", "why": "auto-submitted confirmation"}
    return {"kind": "other", "why": ""}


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
_ALLOWED_PREV = {"", "found", "packed", "ready", "needs_you", "blocked", "submitted"}  # statuses a confirmation may move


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
    """Environment first, then the OS keychain through the optional `keyring` package. Never logged."""
    v = os.environ.get(name)
    if v:
        return v
    try:
        import keyring  # type: ignore
        return keyring.get_password("callback", name)
    except Exception:  # noqa: BLE001
        return None


def from_eml_dir(folder: Path) -> list[dict]:
    if not folder.is_dir():
        return []
    return [parse_message(p.read_bytes()) for p in sorted(folder.glob("*.eml"))]


def from_imap(days: int = 14, folder: str = "INBOX", limit: int = 300, imap_factory=None) -> list[dict]:
    user, pw = secret("CALLBACK_IMAP_USER"), secret("CALLBACK_IMAP_PASSWORD")
    host = secret("CALLBACK_IMAP_HOST") or imap_host_for(user or "")
    if not (host and user and pw):
        raise RuntimeError("IMAP is not set up. Set CALLBACK_IMAP_USER and CALLBACK_IMAP_PASSWORD (an app password from "
                           "your mail provider, kept in your password manager), and CALLBACK_IMAP_HOST if your provider "
                           "is not a common one.")
    port = int(os.environ.get("CALLBACK_IMAP_PORT") or (1143 if host == "127.0.0.1" else 993))
    since = (datetime.now() - timedelta(days=days)).strftime("%d-%b-%Y")
    if imap_factory:
        m = imap_factory(host, port)
    elif port == 993:
        m = imaplib.IMAP4_SSL(host, port, timeout=60)
    else:
        m = imaplib.IMAP4(host, port, timeout=60)
        m.starttls()
    try:
        try:
            m.login(user, pw)
        except imaplib.IMAP4.error as e:
            raise RuntimeError("IMAP sign-in failed. Most providers need an app password, not your normal password.") from e
        typ, _ = m.select(folder, readonly=True)  # EXAMINE: nothing is marked read or changed
        if typ != "OK":
            raise RuntimeError(f"Could not open the folder {folder!r} read-only.")
        typ, data = m.search(None, "SINCE", since)
        ids = (data[0] or b"").split()[-limit:] if data else []
        out = []
        for i in ids:
            typ, msg = m.fetch(i, "(BODY.PEEK[])")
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
            raise RuntimeError("Gmail said the token is not valid or has expired. Make a new one with gmail.readonly scope.") from e
        if e.code in (403, 429):
            raise RuntimeError(f"Gmail refused the request ({e.code}). Stopped; try again later.") from e
        raise


def from_gmail(days: int = 14, limit: int = 200, query: str = "", opener=None) -> list[dict]:
    tok = secret("CALLBACK_GMAIL_TOKEN")
    if not tok:
        raise RuntimeError("Gmail API is not set up: set CALLBACK_GMAIL_TOKEN to an access token with gmail.readonly scope. "
                           "An app password with IMAP (imap.gmail.com) works too.")
    import base64
    q = urllib.parse.quote(f"newer_than:{days}d {query}".strip())
    base = "https://gmail.googleapis.com/gmail/v1/users/me/messages"
    ids = _gmail_get(f"{base}?q={q}&maxResults={int(limit)}", tok, opener).get("messages", [])
    out = []
    for it in ids[:limit]:
        raw = _gmail_get(f"{base}/{urllib.parse.quote(it['id'])}?format=raw", tok, opener).get("raw", "")
        out.append(parse_message(base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4))))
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


def plan_update(row: dict, msg: dict, kind: str, follow_days: int = 7) -> dict:
    """The tracker changes for one matched message. Status only moves forward, and only on clear language."""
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
    if kind in ("other", "otp", "auto_reply", "recruiter"):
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
        if status not in _TERMINAL and STRICT["offer"].search(text):
            sets["status"] = "offer"
        sets["needs_you"] = "offer received: run /offer before you answer"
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


def sync(messages: list[dict], tracker, follow_days: int = 7, state_path: Path | None = None) -> list[dict]:
    """Sort, match and update the tracker. Returns one result per job-related message. Each message applies once."""
    rows = tracker.rows()
    sp = state_path or _state_path()
    seen = _load_seen(sp)
    results = []
    for msg in messages:
        d = classify_detail(msg)
        kind = d["kind"]
        dom = (msg.get("from") or "").split("@")[-1]
        m = match_detail(msg, rows)
        if kind == "other" and not m and not is_ats_domain(dom):
            continue
        row = m["row"] if m else None
        res = {"kind": kind, "why": d["why"], "subject": msg.get("subject"), "from": msg.get("from"), "date": msg.get("date"),
               "id": row.get("id") if row else None, "company": row.get("company") if row else None,
               "match": m["evidence"] if m else "", "action": REPLY_ACTIONS[kind], "changed": {}}
        if kind == "otp":
            res["code"] = otp_code(msg)
        key = msg_key(msg)
        if row and key not in seen:
            sets = plan_update(row, msg, kind, follow_days)
            if sets:
                try:
                    updated = tracker.update(row["id"], **sets)
                    row.update(updated or sets)
                    res["changed"] = sets
                except (ValueError, KeyError) as e:
                    res["error"] = str(e)
            if kind not in ("otp",):
                try:
                    tracker.event(row["id"], f"email_{kind}", json.dumps(
                        {"message": key[:200], "subject": (msg.get("subject") or "")[:150], "match": m["evidence"]})[:400])
                except Exception:  # noqa: BLE001
                    pass
            seen.add(key)
        results.append(res)
    if seen:
        sp.parent.mkdir(parents=True, exist_ok=True)
        sp.write_text(json.dumps(sorted(seen)[-5000:]))
    return results


def confirmed_summary(results: list[dict]) -> dict:
    """Counts for the digest: confirmed, interviews, requests, offers, rejections, unmatched."""
    c = {"confirmed": 0, "interview": 0, "request": 0, "offer": 0, "rejection": 0, "assessment": 0, "unmatched": 0}
    for r in results:
        if not r.get("id") and r["kind"] not in ("otp", "auto_reply"):
            c["unmatched"] += 1
        if r.get("changed", {}).get("status") == "confirmed":
            c["confirmed"] += 1
        elif r["kind"] in c and r.get("id"):
            c[r["kind"]] += 1
    return c
