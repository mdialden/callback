"""Alerts and the daily digest.

Channels: the digest file (always), ntfy push (CALLBACK_NTFY_TOPIC, optional CALLBACK_NTFY_SERVER),
and email to the person themselves over SMTP (CALLBACK_SMTP_HOST, _USER, _PASSWORD, _TO). These only go
to the person; messages to anyone else go through /outreach and its approved queue.
"""
from __future__ import annotations

import os
import smtplib
import urllib.request
from datetime import date, datetime, timedelta, timezone
from email.message import EmailMessage
from pathlib import Path

from . import paths


def due_follow_ups(rows: list[dict], today: date | None = None, days: int = 7) -> list[dict]:
    today = today or date.today()
    out = []
    for r in rows:
        if r.get("status") not in ("submitted", "confirmed") or r.get("reply_at"):
            continue
        due = r.get("follow_up_at")
        if not due and r.get("submitted_at"):
            try:
                due = (datetime.fromisoformat(r["submitted_at"][:10]).date() + timedelta(days=days)).isoformat()
            except ValueError:
                continue
        if due and due[:10] <= today.isoformat():
            out.append({**r, "follow_up_at": due[:10]})
    return out


def digest(rows: list[dict], matches: list[dict] | None = None, replies: list[dict] | None = None,
           today: date | None = None, follow_days: int = 7) -> str:
    today = today or date.today()
    lines = [f"# Callback digest, {today.strftime('%A %d %B %Y')}", ""]
    m = matches or []
    lines += ["## New top matches", ""]
    if m:
        lines += ["| Fit | Employer | Role | Place | Pay |", "|---|---|---|---|---|"]
        lines += [f"| {r.get('fit_score')} | {r.get('company')} | {r.get('title')} | {r.get('location') or ''} | {r.get('pay') or ''} |" for r in m[:10]]
    else:
        lines.append("None today.")
    good = [x for x in (replies or []) if x.get("kind") in ("interview", "offer", "assessment")]
    lines += ["", "## Replies that need you", ""]
    lines += [f"- {x['kind']}: {x.get('company') or x.get('from')} ({x.get('subject')})" for x in good] or ["None."]
    fu = due_follow_ups(rows, today, follow_days)
    lines += ["", "## Follow-ups due", ""]
    lines += [f"- {r.get('company')}, {r.get('title')} (applied {(r.get('submitted_at') or '')[:10]})" for r in fu] or ["None."]
    needs = [r for r in rows if r.get("status") == "needs_you" or r.get("needs_you")]
    lines += ["", "## Needs you", ""]
    lines += [f"- {r.get('company')}, {r.get('title')}: {r.get('needs_you') or 'open the tab and finish it'}" for r in needs] or ["Nothing."]
    return "\n".join(lines) + "\n"


def write_digest(text: str, today: date | None = None) -> Path:
    today = today or date.today()
    p = paths.me("digest", f"{today.isoformat()}.md")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return p


def push_ntfy(title: str, message: str) -> bool:
    topic = os.environ.get("CALLBACK_NTFY_TOPIC")
    if not topic:
        return False
    server = os.environ.get("CALLBACK_NTFY_SERVER", "https://ntfy.sh").rstrip("/")
    req = urllib.request.Request(f"{server}/{topic}", data=message.encode()[:4000], headers={"Title": title[:200]}, method="POST")
    urllib.request.urlopen(req, timeout=15).read()
    return True


def email_self(subject: str, text: str) -> bool:
    host, user, pw, to = (os.environ.get(k) for k in ("CALLBACK_SMTP_HOST", "CALLBACK_SMTP_USER", "CALLBACK_SMTP_PASSWORD", "CALLBACK_SMTP_TO"))
    if not (host and user and pw and to):
        return False
    msg = EmailMessage()
    msg["Subject"], msg["From"], msg["To"] = subject, user, to
    msg.set_content(text)
    with smtplib.SMTP_SSL(host, int(os.environ.get("CALLBACK_SMTP_PORT", "465")), timeout=30) as s:
        s.login(user, pw)
        s.send_message(msg)
    return True


def send(title: str, text: str, channels: list[str] | None = None) -> dict:
    """Send to the person's own channels. Returns which ones went."""
    done = {"file": True}
    for ch in channels or []:
        c = ch.lower()
        try:
            if "ntfy" in c or "push" in c or "phone" in c:
                done["ntfy"] = push_ntfy(title, text)
            elif "email" in c:
                done["email"] = email_self(title, text)
        except Exception as e:  # noqa: BLE001
            done[c] = f"failed: {type(e).__name__}"
    return done
