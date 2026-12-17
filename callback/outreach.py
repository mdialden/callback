"""Outreach queue (playbook 12): drafts by default, sends only what the person approved, spaced and capped.

me/outreach.json holds the queue: each item {id, to, channel, subject, body, status: draft|approved|sent|skipped,
approved_at, sent_at, job_id}. Rules enforced here:
- nothing sends unless status is approved (the person approved it by id);
- the kill switch (me/CALLBACK-OFF) stops all sending;
- daily cap per channel (policy.yaml outreach.daily_caps, default email 10, linkedin 0);
- a random gap of gap_minutes (default 8 to 25) between sends; never a burst;
- LinkedIn sending is off unless the person wrote "I accept the LinkedIn account risk" (answers.yaml permissions.linkedin_risk_accepted).
"""
from __future__ import annotations

import json
import os
import random
import smtplib
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage

from . import paths

DEFAULT_CAPS = {"email": 10, "linkedin": 0}


def _path():
    return paths.me("outreach.json")


def load() -> list[dict]:
    p = _path()
    return json.loads(p.read_text()) if p.is_file() else []


def save(items: list[dict]) -> None:
    _path().parent.mkdir(parents=True, exist_ok=True)
    _path().write_text(json.dumps(items, indent=2))


def now() -> datetime:
    return datetime.now(timezone.utc)


def add_draft(to: str, subject: str, body: str, channel: str = "email", job_id: str = "") -> dict:
    items = load()
    item = {"id": str(max([int(i["id"]) for i in items] + [0]) + 1), "to": to, "channel": channel, "subject": subject,
            "body": body, "status": "draft", "job_id": job_id, "created_at": now().isoformat()}
    items.append(item)
    save(items)
    return item


def approve(ids: list[str]) -> list[dict]:
    items = load()
    hit = []
    for i in items:
        if i["id"] in ids and i["status"] == "draft":
            i["status"], i["approved_at"] = "approved", now().isoformat()
            hit.append(i)
    save(items)
    return hit


def sent_today(items: list[dict], channel: str) -> int:
    day = now().date().isoformat()
    return sum(1 for i in items if i["channel"] == channel and i["status"] == "sent" and (i.get("sent_at") or "")[:10] == day)


def next_allowed(items: list[dict], gap: tuple[int, int] = (8, 25)) -> datetime:
    last = max([datetime.fromisoformat(i["sent_at"]) for i in items if i.get("sent_at")] or [now() - timedelta(days=1)])
    return last + timedelta(minutes=random.randint(*gap))


def send_one(item: dict) -> None:
    if item["channel"] != "email":
        raise RuntimeError(f"{item['channel']} sending is not automated; copy the draft and send it yourself")
    host, user, pw = (os.environ.get(k) for k in ("CALLBACK_SMTP_HOST", "CALLBACK_SMTP_USER", "CALLBACK_SMTP_PASSWORD"))
    if not (host and user and pw):
        raise RuntimeError("email sending is not set up (CALLBACK_SMTP_HOST, CALLBACK_SMTP_USER, CALLBACK_SMTP_PASSWORD)")
    msg = EmailMessage()
    msg["Subject"], msg["From"], msg["To"] = item["subject"], user, item["to"]
    msg.set_content(item["body"])
    with smtplib.SMTP_SSL(host, int(os.environ.get("CALLBACK_SMTP_PORT", "465")), timeout=30) as s:
        s.login(user, pw)
        s.send_message(msg)


def run(policy: dict | None = None, answers: dict | None = None, dry_run: bool = True, sender=send_one) -> list[str]:
    """Send at most one approved item now if every rule allows it. Returns what happened, in plain words."""
    if paths.is_killed() or paths.me("OUTREACH-OFF").exists():
        return ["Stopped: the kill switch is on (/schedule start turns it off). Nothing sent."]
    out = (policy or {}).get("outreach") or {}
    caps = {**DEFAULT_CAPS, **(out.get("daily_caps") or {})}
    gap = tuple(out.get("gap_minutes") or (8, 25))
    li_ok = str(((answers or {}).get("permissions") or {}).get("linkedin_risk_accepted", "")).lower() in ("yes", "true")
    items = load()
    queue = [i for i in items if i["status"] == "approved"]
    if not queue:
        return ["Nothing approved to send. Drafts wait for your yes: /outreach approve <id>."]
    if items and any(i.get("sent_at") for i in items) and now() < next_allowed(items, gap):
        return [f"Waiting: the next send is allowed after {next_allowed(items, gap).strftime('%H:%M')} UTC (no bursts)."]
    for i in queue:
        ch = i["channel"]
        if ch == "linkedin" and not li_ok:
            i["status"] = "skipped"
            i["note"] = "LinkedIn sending needs your written risk acceptance"
            continue
        if sent_today(items, ch) >= int(caps.get(ch, 0)):
            continue
        if dry_run:
            save(items)
            return [f"Dry run: would send #{i['id']} to {i['to']} ({ch})."]
        try:
            sender(i)
        except Exception as e:  # noqa: BLE001
            i["note"] = str(e)
            save(items)
            return [f"Not sent #{i['id']}: {e}"]
        i["status"], i["sent_at"] = "sent", now().isoformat()
        save(items)
        return [f"Sent #{i['id']} to {i['to']}."]
    save(items)
    return ["Daily caps reached or nothing sendable; the rest waits for tomorrow."]
