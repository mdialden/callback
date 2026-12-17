"""Read job email (level L3): confirmations, replies, login codes. Read-only.

Sources:
- IMAP, opened read-only (EXAMINE). Host, user and an app password come from the environment
  (CALLBACK_IMAP_HOST, CALLBACK_IMAP_USER, CALLBACK_IMAP_PASSWORD) or the OS keychain; never from a file.
- Gmail API with an OAuth access token the person created (CALLBACK_GMAIL_TOKEN), scope gmail.readonly.
- .eml files in a folder (me/inbox/), for testing or for people who forward mail.

classify(msg) -> confirmation | rejection | interview | assessment | offer | otp | recruiter | other
match(msg, tracker_rows) -> tracker row or None
Confirmation emails turn a tracker row into `confirmed` with the email as proof.
"""
from __future__ import annotations

import email
import imaplib
import json
import os
import re
import urllib.request
from datetime import datetime, timedelta, timezone
from email.header import decode_header, make_header
from email.utils import parseaddr, parsedate_to_datetime
from pathlib import Path

from .dedupe import norm_company, norm_title

KINDS = [
    ("otp", r"\b(verification|security|one[- ]time|login|sign[- ]in|access) code\b|\bverify your (email|account)\b|\bpasscode\b"),
    ("offer", r"\b(offer letter|pleased to offer|extend (you )?an offer|employment offer|job offer)\b"),
    ("interview", r"\b(interview|schedule (a|some) time|phone screen|availability for a (call|chat)|next steps? .{0,30}(call|conversation)|"
                  r"book a time|calendly|meet with (our|the) team)\b"),
    ("assessment", r"\b(assessment|skills test|take-?home|hackerrank|codility|testgorilla|criteria corp|questionnaire to complete)\b"),
    ("rejection", r"\b(not (to )?(move|moving) forward|unfortunately|other candidates|not been selected|decided to pursue|"
                  r"position has been filled|will not be progressing|regret to inform|no longer under consideration)\b"),
    ("confirmation", r"\b(thank you for (applying|your application|your interest)|application (was )?(received|submitted)|"
                     r"we('ve| have) received your application|received your application|application confirmation|successfully applied)\b"),
    ("recruiter", r"\b(recruiter|talent acquisition|came across your profile|reaching out about (a|an) (role|opportunity))\b"),
]
OTP_RE = re.compile(r"(?<![\d-])(\d{6}|\d{4}|\d{8}|[A-Z0-9]{3}-[A-Z0-9]{3})(?![\d-])")


def _dec(v) -> str:
    try:
        return str(make_header(decode_header(v or "")))
    except Exception:  # noqa: BLE001
        return v or ""


def parse_message(raw: bytes) -> dict:
    m = email.message_from_bytes(raw)
    body = ""
    parts = m.walk() if m.is_multipart() else [m]
    html_body = ""
    for p in parts:
        ctype = p.get_content_type()
        if p.get_content_disposition() == "attachment":
            continue
        try:
            payload = p.get_payload(decode=True) or b""
            text = payload.decode(p.get_content_charset() or "utf-8", errors="replace")
        except Exception:  # noqa: BLE001
            continue
        if ctype == "text/plain" and not body:
            body = text
        elif ctype == "text/html" and not html_body:
            html_body = text
    if not body and html_body:
        from .sources.base import strip_html
        body = strip_html(html_body)
    try:
        when = parsedate_to_datetime(m.get("Date")).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except Exception:  # noqa: BLE001
        when = ""
    name, addr = parseaddr(_dec(m.get("From")))
    return {"id": m.get("Message-ID") or "", "from_name": name, "from": addr.lower(), "subject": _dec(m.get("Subject")),
            "date": when, "body": body[:20000]}


def classify(msg: dict) -> str:
    blob = f"{msg.get('subject', '')}\n{msg.get('body', '')[:4000]}"
    for kind, rx in KINDS:
        if re.search(rx, blob, re.I):
            if kind == "otp" and not OTP_RE.search(blob):
                continue
            return kind
    return "other"


def otp_code(msg: dict) -> str | None:
    blob = f"{msg.get('subject', '')}\n{msg.get('body', '')}"
    m = re.search(r"(?:code|passcode)[^\d]{0,40}(\d{4,8})", blob, re.I) or OTP_RE.search(blob)
    return m.group(1) if m else None


ATS_SENDERS = r"greenhouse|lever|ashby|workday|myworkday|smartrecruiters|workable|icims|bamboohr|jobvite|recruitee|teamtailor|taleo|successfactors|indeed|linkedin|ziprecruiter|adp|ukg|dayforce|breezy|jazzhr|pinpoint"


def match(msg: dict, rows: list[dict]) -> dict | None:
    """Best tracker row for this email, by company name and title words; None when unsure."""
    blob = f"{msg.get('from_name', '')} {msg.get('from', '')} {msg.get('subject', '')} {msg.get('body', '')[:3000]}".lower()
    best, score = None, 0
    for r in rows:
        comp = norm_company(r.get("company", ""))
        if not comp:
            continue
        s = 0
        if comp and re.search(r"\b" + re.escape(comp) + r"\b", blob):
            s += 3
        dom = comp.replace(" ", "")
        if dom and dom in (msg.get("from") or ""):
            s += 2
        tw = [w for w in norm_title(r.get("title", "")).split() if len(w) > 3]
        if tw and sum(w in blob for w in tw) >= max(1, len(tw) // 2):
            s += 2
        if s > score:
            best, score = r, s
    return best if score >= 3 else None


def from_eml_dir(folder: Path) -> list[dict]:
    if not folder.is_dir():
        return []
    return [parse_message(p.read_bytes()) for p in sorted(folder.glob("*.eml"))]


def from_imap(days: int = 14, folder: str = "INBOX", limit: int = 300) -> list[dict]:
    host, user, pw = (os.environ.get("CALLBACK_IMAP_HOST"), os.environ.get("CALLBACK_IMAP_USER"),
                      os.environ.get("CALLBACK_IMAP_PASSWORD"))
    if not (host and user and pw):
        raise RuntimeError("IMAP not set up: set CALLBACK_IMAP_HOST, CALLBACK_IMAP_USER and CALLBACK_IMAP_PASSWORD "
                           "(an app password from your mail provider; keep it in your password manager)")
    since = (datetime.now() - timedelta(days=days)).strftime("%d-%b-%Y")
    m = imaplib.IMAP4_SSL(host)
    try:
        m.login(user, pw)
        m.select(folder, readonly=True)  # EXAMINE: nothing is marked read or changed
        typ, data = m.search(None, f'(SINCE "{since}")')
        ids = (data[0] or b"").split()[-limit:]
        out = []
        for i in ids:
            typ, msg = m.fetch(i, "(BODY.PEEK[])")
            if msg and isinstance(msg[0], tuple):
                out.append(parse_message(msg[0][1]))
        return out
    finally:
        try:
            m.logout()
        except Exception:  # noqa: BLE001
            pass


def from_gmail(days: int = 14, limit: int = 200) -> list[dict]:
    tok = os.environ.get("CALLBACK_GMAIL_TOKEN")
    if not tok:
        raise RuntimeError("Gmail API not set up: set CALLBACK_GMAIL_TOKEN to an access token with gmail.readonly scope")
    import base64

    def get(url):
        req = urllib.request.Request(url, headers={"Authorization": f"Bearer {tok}"})
        return json.load(urllib.request.urlopen(req, timeout=30))
    q = urllib.request.quote(f"newer_than:{days}d")
    ids = get(f"https://gmail.googleapis.com/gmail/v1/users/me/messages?q={q}&maxResults={limit}").get("messages", [])
    out = []
    for it in ids:
        raw = get(f"https://gmail.googleapis.com/gmail/v1/users/me/messages/{it['id']}?format=raw").get("raw", "")
        out.append(parse_message(base64.urlsafe_b64decode(raw + "==")))
    return out


def sync(messages: list[dict], tracker) -> list[dict]:
    """Classify, match and update the tracker. Returns one result per job-related message."""
    rows = tracker.rows()
    results = []
    for msg in messages:
        kind = classify(msg)
        if kind == "other" and not re.search(ATS_SENDERS, msg.get("from", "")):
            continue
        row = match(msg, rows)
        res = {"kind": kind, "subject": msg.get("subject"), "from": msg.get("from"), "date": msg.get("date"),
               "id": row.get("id") if row else None, "company": row.get("company") if row else None}
        if kind == "otp":
            res["code"] = otp_code(msg)
        if row:
            proof = f"email {msg.get('date', '')[:10]}: {msg.get('subject', '')[:80]}"
            if kind == "confirmation" and row.get("status") not in ("confirmed", "interview", "offer", "rejected"):
                tracker.update(row["id"], status="confirmed", evidence_kind="email", evidence_ref=proof,
                               submitted_at=row.get("submitted_at") or msg.get("date", ""))
            elif kind in ("interview", "assessment", "offer", "rejection"):
                status = {"interview": "interview", "assessment": "interview", "offer": "offer", "rejection": "rejected"}[kind]
                tracker.update(row["id"], status=status, reply_at=msg.get("date", ""), reply_kind=kind,
                               evidence_kind=row.get("evidence_kind") or "email", evidence_ref=row.get("evidence_ref") or proof)
        results.append(res)
    return results
