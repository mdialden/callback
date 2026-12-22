"""Outreach queue (playbook 12): drafts by default; sends only what the person approved, spaced, capped and in hours.

me/outreach.json holds the queue. Each item: {id, to, channel, kind, subject, body, status, job_id, created_at,
approved_at, approved_hash, sent_at, note}. Status: draft -> approved -> sent, or dropped / skipped.
Without a mail server of their own (most people), an approved draft opens in the person's own mail and they press Send.

Rules enforced here, in this order, every time:
- the kill switch (me/CALLBACK-OFF) or the outreach stop file (policy outreach.kill_switch_file, default
  me/OUTREACH-OFF) stops all sending;
- only items the person approved by id send, and an approved item whose text changed after approval goes back to draft;
- sending happens only on the allowed days and hours (policy outreach.hours "09:00-17:00", outreach.days, default
  Monday to Friday, 09:00 to 17:00, in outreach.timezone or the computer's own time zone);
- a daily cap per channel and per channel.kind (policy outreach.daily_caps; default email 10, linkedin 0);
- a random gap between sends (outreach.gap_minutes, default 8 to 25), picked once and saved, never a burst;
- no second message to the same person within 3 days, at most 3 messages to one person in all;
- LinkedIn sends only when the person wrote that they accept the account risk (answers.yaml
  permissions.linkedin_risk_accepted) AND set a LinkedIn cap above 0 AND a LinkedIn sender is supplied;
- any warning (a limit, a CAPTCHA, a restriction notice, a 403 or 429) writes the stop file and stops everything.
Scheduled runs send at most one item per run. Nothing is sent by default: run() is a dry run unless dry_run=False.
"""
from __future__ import annotations

import hashlib
import json
import os
import random
import re
import smtplib
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from pathlib import Path
from urllib.parse import quote

from . import paths

DEFAULT_CAPS = {"email": 10, "linkedin": 0}
DEFAULT_GAP = (8, 25)
DEFAULT_HOURS = "09:00-17:00"
DEFAULT_DAYS = ("mon", "tue", "wed", "thu", "fri")
DAY_NAMES = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
SAME_PERSON_DAYS = 3
MAX_PER_PERSON = 3
WARNING_RE = re.compile(r"\b(captcha|challenge|unusual activity|restricted|suspended|limit (reached|exceeded)|weekly limit|"
                        r"too many|rate.?limit|temporarily blocked|verify (it'?s|you are) (you|human)|429|403)\b", re.I)


OPEN_SLOT = re.compile(r"\[[a-z][^\]\n]{5,100}\](?!\()")  # "[two or three days and times that work]"


class OutreachWarning(RuntimeError):
    """Raised by a sender when the platform shows any warning. Stops all sending."""


def _path() -> Path:
    return paths.me("outreach.json")


def _state_path() -> Path:
    return paths.me("runs", "outreach-state.json")


def load() -> list[dict]:
    p = _path()
    return json.loads(p.read_text()) if p.is_file() else []


def save(items: list[dict]) -> None:
    _path().parent.mkdir(parents=True, exist_ok=True)
    tmp = _path().with_suffix(".tmp")
    tmp.write_text(json.dumps(items, indent=2))
    tmp.replace(_path())


def _state() -> dict:
    try:
        return json.loads(_state_path().read_text())
    except Exception:  # noqa: BLE001
        return {}


def _save_state(s: dict) -> None:
    _state_path().parent.mkdir(parents=True, exist_ok=True)
    _state_path().write_text(json.dumps(s, indent=2))


def now() -> datetime:
    return datetime.now(timezone.utc)


def _log(line: str) -> None:
    p = paths.me("runs", "outreach.log")
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("a", encoding="utf-8") as f:
        f.write(f"{now().isoformat(timespec='seconds')} {line}\n")


def _hash(item: dict) -> str:
    return hashlib.sha256(f"{item.get('to')}\n{item.get('channel')}\n{item.get('subject')}\n{item.get('body')}".encode()).hexdigest()[:16]


# ---------------------------------------------------------------- queue

def add_draft(to: str, subject: str, body: str, channel: str = "email", job_id: str = "", kind: str = "message", no_address: bool = False) -> dict:
    if not to and not no_address:
        raise ValueError("a draft needs a recipient")
    items = load()
    item = {"id": str(max([int(i["id"]) for i in items if str(i.get("id", "")).isdigit()] + [0]) + 1), "to": to,
            "channel": channel.lower(), "kind": kind, "subject": subject, "body": body, "status": "draft", "job_id": job_id,
            "created_at": now().isoformat()}
    items.append(item)
    save(items)
    return item


def approve(ids: list[str]) -> list[dict]:
    """The person's yes, by id. Only drafts can be approved; the approved text is fingerprinted."""
    items = load()
    hit = []
    for i in items:
        if i["id"] in [str(x) for x in ids] and i["status"] == "draft":
            if OPEN_SLOT.search(f"{i.get('subject')}\n{i.get('body')}"):
                i["note"] = "not approved: fill the [slots] first, with: callback outreach edit"
                continue
            i["status"], i["approved_at"], i["approved_hash"] = "approved", now().isoformat(), _hash(i)
            hit.append(i)
    save(items)
    return hit


def edit(item_id: str, **changes) -> dict:
    """Change a draft or approved item. An approved item goes back to draft and needs a fresh yes."""
    items = load()
    for i in items:
        if i["id"] == str(item_id):
            if i["status"] not in ("draft", "approved"):
                raise ValueError(f"#{item_id} is {i['status']} and cannot be edited")
            i.update({k: v for k, v in changes.items() if k in ("to", "subject", "body", "channel", "kind")})
            if i["status"] == "approved":
                i["status"], i["note"] = "draft", "edited after approval; approve again to send"
                i.pop("approved_hash", None)
            save(items)
            return i
    raise KeyError(f"no outreach item #{item_id}")


def drop(ids: list[str]) -> list[dict]:
    items = load()
    hit = [i for i in items if i["id"] in [str(x) for x in ids] and i["status"] in ("draft", "approved")]
    for i in hit:
        i["status"] = "dropped"
    save(items)
    return hit


# ---------------------------------------------------------------- rules

def stop_file(policy: dict | None = None) -> Path:
    f = str(((policy or {}).get("outreach") or {}).get("kill_switch_file") or "me/OUTREACH-OFF")
    f = f[3:] if f.startswith("me/") else f
    p = Path(f).expanduser()
    return p if p.is_absolute() else paths.me(*p.parts)


def is_stopped(policy: dict | None = None) -> str | None:
    if paths.is_killed():
        return "the kill switch is on (/schedule start turns it off)"
    sf = stop_file(policy)
    if sf.exists() or paths.me("OUTREACH-OFF").exists():
        why = (sf if sf.exists() else paths.me("OUTREACH-OFF")).read_text(errors="replace").strip().splitlines()[:1]
        return f"outreach is stopped ({why[0] if why else 'stop file present'}); delete {sf.name} in me/ after checking the account"
    return None


def warn(reason: str, policy: dict | None = None) -> str:
    """Stop all outreach after any warning. Only the person turns it back on."""
    sf = stop_file(policy)
    sf.parent.mkdir(parents=True, exist_ok=True)
    sf.write_text(f"{reason}\n{now().isoformat()}\n")
    _log(f"STOP: {reason}")
    return f"Stopped all outreach: {reason}. Check the account yourself, then delete {sf} to allow sending again."


def _tz(policy_out: dict, clock_now: datetime) -> datetime:
    tzname = policy_out.get("timezone")
    if tzname:
        try:
            from zoneinfo import ZoneInfo
            return clock_now.astimezone(ZoneInfo(str(tzname)))
        except Exception:  # noqa: BLE001
            pass
    return clock_now if clock_now.tzinfo else clock_now.astimezone()


def in_hours(policy_out: dict, local: datetime) -> tuple[bool, str]:
    days = policy_out.get("days") or DEFAULT_DAYS
    if isinstance(days, str):
        days = [d.strip()[:3].lower() for d in days.replace(" ", ",").split(",") if d.strip()]
    days = [str(d)[:3].lower() for d in days]
    hours = policy_out.get("hours") or DEFAULT_HOURS
    if isinstance(hours, (list, tuple)) and len(hours) == 2:
        hours = f"{int(hours[0]):02d}:00-{int(hours[1]):02d}:00"
    try:
        a, b = (datetime.strptime(x.strip(), "%H:%M").time() for x in str(hours).split("-", 1))
    except ValueError:
        a, b = (datetime.strptime(x, "%H:%M").time() for x in DEFAULT_HOURS.split("-"))
    if DAY_NAMES[local.weekday()] not in days:
        return False, f"today is not a sending day ({', '.join(days)})"
    if not (a <= local.time() < b):
        return False, f"outside sending hours ({a.strftime('%H:%M')}-{b.strftime('%H:%M')})"
    return True, ""


def sent_today(items: list[dict], channel: str, kind: str | None = None, today: str | None = None) -> int:
    day = today or now().date().isoformat()
    return sum(1 for i in items if i["channel"] == channel and i["status"] == "sent" and (i.get("sent_at") or "")[:10] == day
               and (kind is None or i.get("kind", "message") == kind))


def next_allowed(items: list[dict], gap: tuple[int, int] = DEFAULT_GAP, at: datetime | None = None) -> datetime:
    """When the next send may happen: the saved time if there is one, otherwise last send plus a fresh random gap."""
    st = _state().get("next_after")
    if st:
        return datetime.fromisoformat(st)
    sent = [datetime.fromisoformat(i["sent_at"]) for i in items if i.get("sent_at")]
    if not sent:
        return (at or now()) - timedelta(seconds=1)
    return max(sent) + timedelta(minutes=random.randint(*gap))


def _person_ok(items: list[dict], item: dict, at: datetime) -> str | None:
    to = (item.get("to") or "").strip().lower()
    prior = [i for i in items if i is not item and i["status"] == "sent" and (i.get("to") or "").strip().lower() == to]
    if len(prior) >= MAX_PER_PERSON:
        return f"already {len(prior)} messages to this person"
    recent = [i for i in prior if at - datetime.fromisoformat(i["sent_at"]) < timedelta(days=SAME_PERSON_DAYS)]
    if recent:
        return f"messaged this person less than {SAME_PERSON_DAYS} days ago"
    return None


def linkedin_allowed(answers: dict | None, caps: dict) -> bool:
    perm = str(((answers or {}).get("permissions") or {}).get("linkedin_risk_accepted", "")).strip().lower()
    return perm in ("yes", "true", "i accept the linkedin account risk") and int(caps.get("linkedin", 0) or 0) > 0


# ---------------------------------------------------------------- the usual way: the person's own mail, filled in, and they press Send

def can_send() -> bool:
    return all(os.environ.get(k) for k in ("CALLBACK_SMTP_HOST", "CALLBACK_SMTP_USER", "CALLBACK_SMTP_PASSWORD"))


def compose_link(item: dict, own: str = "") -> str:
    """A page of the person's own mail with the message filled in. Their mail program when the provider has no such page."""
    dom = own.rsplit("@", 1)[-1].lower()
    to, su, body = (quote(str(item.get(k) or ""), safe="@") for k in ("to", "subject", "body"))
    if dom in ("gmail.com", "googlemail.com"):
        return f"https://mail.google.com/mail/?view=cm&fs=1&authuser={quote(own)}&to={to}&su={su}&body={body}"
    if re.match(r"(outlook|hotmail|live|msn)\.", dom):
        return f"https://outlook.live.com/mail/0/deeplink/compose?to={to}&subject={su}&body={body}"
    return f"mailto:{to}?subject={su}&body={body}"


def open_in_mail(ids: list[str] | None = None, own: str = "", opener=None, policy: dict | None = None) -> str:
    """Open one approved draft in the person's own mail. Nothing is sent: they press Send."""
    stopped = is_stopped(policy)
    if stopped:
        return f"Stopped: {stopped}. Nothing was opened."
    want = [str(x) for x in ids or []]
    ready = [i for i in load() if i["status"] == "approved" and i["channel"] == "email" and i.get("approved_hash") == _hash(i) and (not want or i["id"] in want)]
    if not ready:
        return "No approved draft to open. Show the person the draft; after their yes: callback outreach approve <#>."
    i = ready[0]
    if opener is None:
        from .connect import open_page as opener
    if not opener(compose_link(i, own)):
        return f"Their mail could not be opened from here. Show them the text of #{i['id']}, to copy into a new email" + (f" to {i['to']}." if i["to"] else ".")
    more = f" {len(ready) - 1} more after this one: callback outreach open." if len(ready) > 1 else ""
    return (f"NOT SENT YET. #{i['id']} is open in the person's own mail, filled in" + (f", to {i['to']}" if i["to"] else ", without an address: Callback does not know one, so they fill in To")
            + f". They read it and press Send there. When they say that they did: callback outreach sent {i['id']}.{more}")


def sent_by_person(ids: list[str]) -> list[dict]:
    """The person says that they pressed Send."""
    items = load()
    hit = [i for i in items if i["id"] in [str(x) for x in ids] and i["status"] == "approved"]
    for i in hit:
        i.update(status="sent", sent_at=now().isoformat(), note="sent by the person, on their word")
    save(items)
    return hit


# ---------------------------------------------------------------- sending

def send_one(item: dict, smtp_factory=None) -> None:
    """Email from the person's own account. Other channels have no built-in sender."""
    if item["channel"] != "email":
        raise RuntimeError(f"{item['channel']} sending is not automated here; copy the draft and send it yourself")
    host, user, pw = (os.environ.get(k) for k in ("CALLBACK_SMTP_HOST", "CALLBACK_SMTP_USER", "CALLBACK_SMTP_PASSWORD"))
    if not (host and user and pw):
        raise RuntimeError("email sending is not set up (CALLBACK_SMTP_HOST, CALLBACK_SMTP_USER, CALLBACK_SMTP_PASSWORD)")
    msg = EmailMessage()
    msg["Subject"], msg["From"], msg["To"] = item["subject"], os.environ.get("CALLBACK_SMTP_FROM") or user, item["to"]
    msg.set_content(item["body"])
    port = int(os.environ.get("CALLBACK_SMTP_PORT", "465"))
    if smtp_factory:
        s = smtp_factory(host, port)
    elif port == 465:
        s = smtplib.SMTP_SSL(host, port, timeout=30)
    else:
        s = smtplib.SMTP(host, port, timeout=30)
        s.starttls()
    with s:
        s.login(user, pw)
        s.send_message(msg)


def run(policy: dict | None = None, answers: dict | None = None, dry_run: bool = True, sender=send_one,
        senders: dict | None = None, clock=None) -> list[str]:
    """Send at most one approved item now if every rule allows it. Returns what happened, in plain words.

    sender: the email sender. senders: optional {channel: fn} for other channels (a LinkedIn sender must be passed
    here; there is none built in). clock: a function returning an aware datetime (tests)."""
    stopped = is_stopped(policy)
    if stopped:
        return [f"Stopped: {stopped}. Nothing sent."]
    out = (policy or {}).get("outreach") or {}
    caps = {**DEFAULT_CAPS, **(out.get("daily_caps") or {})}
    gap = tuple(out.get("gap_minutes") or DEFAULT_GAP)
    at = (clock or now)()
    items = load()
    for i in items:  # anything edited behind the approval goes back to draft
        if i["status"] == "approved" and i.get("approved_hash") and i["approved_hash"] != _hash(i):
            i["status"], i["note"] = "draft", "changed after approval; approve again to send"
    queue = [i for i in items if i["status"] == "approved"]
    if not queue:
        save(items)
        return ["Nothing approved to send. Drafts wait for your yes: /outreach approve <id>."]
    ok, why = in_hours(out, _tz(out, at))
    if not ok:
        save(items)
        return [f"Waiting: {why}. Approved items stay queued."]
    nxt = next_allowed(items, gap, at)
    if at < nxt:
        save(items)
        return [f"Waiting: the next send is allowed after {nxt.strftime('%H:%M')} UTC (no bursts)."]
    held = []
    send_map = {"email": sender, **(senders or {})}
    li_ok = linkedin_allowed(answers, caps)
    today = at.astimezone(timezone.utc).date().isoformat()
    for i in queue:
        ch, kind = i["channel"], i.get("kind", "message")
        if ch == "linkedin" and not (li_ok and "linkedin" in (senders or {})):
            held.append(f"#{i['id']} (LinkedIn needs your written risk acceptance, a cap above 0 and the browser sender)")
            continue
        if ch not in send_map:
            held.append(f"#{i['id']} ({ch} has no sender; copy the draft and send it yourself)")
            continue
        cap_kind = caps.get(f"{ch}.{kind}")
        if sent_today(items, ch, today=today) >= int(caps.get(ch, 0) or 0) or (
                cap_kind is not None and sent_today(items, ch, kind, today=today) >= int(cap_kind)):
            held.append(f"#{i['id']} ({ch} daily cap reached)")
            continue
        if not i.get("to"):
            held.append(f"#{i['id']} (no address: callback outreach open {i['id']})")
            continue
        person = _person_ok(items, i, at)
        if person:
            held.append(f"#{i['id']} ({person})")
            continue
        if dry_run:
            save(items)
            return [f"Dry run: would send #{i['id']} to {i['to']} ({ch}). Nothing sent."]
        try:
            send_map[ch](i)
        except OutreachWarning as e:
            i["note"] = f"warning: {e}"
            save(items)
            return [warn(f"{ch} warning on #{i['id']}: {e}", policy)]
        except Exception as e:  # noqa: BLE001
            i["note"] = str(e)[:300]
            save(items)
            if WARNING_RE.search(str(e)):
                return [warn(f"{ch} warning on #{i['id']}: {e}", policy)]
            _log(f"not sent #{i['id']}: {e}")
            return [f"Not sent #{i['id']}: {e}"]
        i["status"], i["sent_at"] = "sent", at.astimezone(timezone.utc).isoformat()
        save(items)
        _save_state({**_state(), "next_after": (at + timedelta(minutes=random.randint(*gap))).astimezone(timezone.utc).isoformat()})
        _log(f"sent #{i['id']} ({ch}) to {i['to']}")
        return [f"Sent #{i['id']} to {i['to']}."]
    save(items)
    return ["Nothing sendable now: " + "; ".join(held) + ". The rest waits."] if held else ["Nothing sendable now."]


def summary(items: list[dict] | None = None) -> dict:
    items = load() if items is None else items
    c: dict = {}
    for i in items:
        c[i["status"]] = c.get(i["status"], 0) + 1
    return c
