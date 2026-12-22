"""Alerts and the daily digest. Everything here goes only to the person themselves.

Channels (each optional; values come from the environment or the computer's password store, never from files;
`callback connect alerts` sets one up):
- file: me/digest/<date>.md, always written.
- desktop: a notification on this computer.
- ntfy: CALLBACK_NTFY_TOPIC, optional CALLBACK_NTFY_SERVER (default https://ntfy.sh) and CALLBACK_NTFY_TOKEN.
- email: to themselves over SMTP. CALLBACK_SMTP_HOST, _USER, _PASSWORD, _TO, optional _PORT (465 SSL, 587 STARTTLS).
- slack: CALLBACK_SLACK_WEBHOOK (an incoming-webhook URL).
- discord: CALLBACK_DISCORD_WEBHOOK.
- telegram: CALLBACK_TELEGRAM_TOKEN and CALLBACK_TELEGRAM_CHAT_ID (their own chat with their own bot).
Messages to anyone else go through /outreach and its approved queue.

A 403 or 429 from a channel marks it failed for this run; it is not retried.
"""
from __future__ import annotations

import json
import os
import platform
import shutil
import smtplib
import subprocess
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta
from email.message import EmailMessage
from pathlib import Path

from . import paths, pay as pay_words

CHANNELS = ("file", "desktop", "ntfy", "email", "slack", "discord", "telegram")
ALIASES = {"push": "ntfy", "phone": "ntfy", "ntfy": "ntfy", "mail": "email", "email": "email", "e-mail": "email",
           "slack": "slack", "discord": "discord", "telegram": "telegram", "file": "file", "chat": "file", "digest": "file",
           "desktop": "desktop", "computer": "desktop", "notification": "desktop", "notifications": "desktop"}
LIMITS = {"desktop": 200, "ntfy": 4000, "slack": 39000, "discord": 1900, "telegram": 4000, "email": 200000}
POSITIVE = ("interview", "offer", "assessment", "request")
OPEN_STATUSES = ("submitted", "confirmed")


def secret(name: str) -> str | None:
    from . import keystore
    return keystore.get(name)


# ---------------------------------------------------------------- what is due

def _d(s) -> date | None:
    try:
        return datetime.fromisoformat(str(s)[:10]).date()
    except (TypeError, ValueError):
        return None


def due_follow_ups(rows: list[dict], today: date | None = None, days: int = 7) -> list[dict]:
    """Submitted or confirmed applications with no reply whose follow-up date has come."""
    today = today or date.today()
    out = []
    for r in rows:
        if r.get("status") not in OPEN_STATUSES or r.get("reply_at"):
            continue
        due = _d(r.get("follow_up_at"))
        if not due and r.get("submitted_at"):
            start = _d(r["submitted_at"])
            due = start + timedelta(days=days) if start else None
        if due and due <= today:
            out.append({**r, "follow_up_at": due.isoformat()})
    return out


def closing_soon(rows: list[dict], today: date | None = None, days: int = 3) -> list[dict]:
    today = today or date.today()
    out = []
    for r in rows:
        c = _d(r.get("closes_at"))
        if c and today <= c <= today + timedelta(days=days) and r.get("status") in ("found", "packed", "ready", "needs_you"):
            out.append(r)
    return sorted(out, key=lambda r: r.get("closes_at", ""))


def channels_from(answers: dict | None) -> list[str]:
    """The person's alert channels from answers.yaml (preferences.alert_channel or alert_channels; text or list)."""
    pref = (answers or {}).get("preferences") or {}
    raw = pref.get("alert_channels") or pref.get("alert_channel") or []
    if isinstance(raw, str):
        raw = [x for x in raw.replace(" and ", ",").replace("/", ",").split(",")]
    out = []
    for x in raw:
        words = str(x).strip().lower().split()
        c = ALIASES.get(" ".join(words)) or next((ALIASES[w] for w in words if w in ALIASES), None)
        if c and c not in out:
            out.append(c)
    return out


def working_channels(answers: dict | None) -> list[str]:
    """The chosen channels that are really set up; this computer when there are none, so an alert is never lost."""
    st = setup_status()
    return [c for c in channels_from(answers) if st.get(c) == "ready"] or ["desktop"]


# ---------------------------------------------------------------- digest

_HELP = {
    "matches": "These scored highest today. Pick the ones you want and say /tailor with the number.",
    "replies": "An employer wrote back. Answer these first, ideally today.",
    "follow": "No reply yet. A short, polite follow-up is normal now. Say /inbox to get drafts.",
    "closing": "These close soon. Apply or skip them before the date.",
    "needs": "Callback stopped here and needs an answer or a click from you.",
}


def digest(rows: list[dict], matches: list[dict] | None = None, replies: list[dict] | None = None,
           today: date | None = None, follow_days: int = 7, guidance: str = "some_help",
           blanks: list[str] | None = None) -> str:
    """The daily digest as Markdown. guidance: step_by_step adds one plain line per section; just_do_it is terse.
    blanks: setup answers left for later (answers.yaml needs_you)."""
    today = today or date.today()
    step = guidance == "step_by_step"
    terse = guidance == "just_do_it"
    moved = {str(r.get("id")) for r in rows if r.get("status") not in ("found", "shortlisted", "", None)}
    m = [x for x in matches or [] if str(x.get("id", "")) not in moved]  # already being worked on: not new
    good = [x for x in (replies or []) if x.get("kind") in POSITIVE]
    fu = due_follow_ups(rows, today, follow_days)
    cs = closing_soon(rows, today)
    needs = [r for r in rows if r.get("status") == "needs_you" or (r.get("needs_you") and r.get("status") not in
                                                                    ("rejected", "withdrawn", "closed"))]
    blanks = [str(b) for b in blanks or [] if b]
    lines = [f"# Callback digest, {today.strftime('%A %d %B %Y')}", ""]
    if not terse:
        def _n(k, one, many):
            return f"{k} {one if k == 1 else many}"
        lines += [f"{_n(len(m), 'new match', 'new matches')}, {_n(len(good), 'reply', 'replies')} that need you, "
                  f"{_n(len(fu), 'follow-up', 'follow-ups')} due, "
                  f"{len(cs)} closing soon, {len(needs) + len(blanks)} waiting on you.", ""]

    def section(title, key, body, empty):
        lines.extend([f"## {title}", ""])
        if step and body:
            lines.extend([_HELP[key], ""])
        lines.extend(body or [empty])
        lines.append("")

    section("New top matches", "matches",
            (["| # | Fit | Employer | Role | Place | Pay | Link |", "|---|---|---|---|---|---|---|"] +
             [f"| {r.get('id', '')} | {r.get('fit_score', '')} | {r.get('company', '')} | {r.get('title', '')} | {r.get('location') or ''} | "
              f"{pay_words.of(r)} | {r.get('url') or ''} |" for r in m[:10]]) if m else [], "None today.")
    section("Replies that need you", "replies",
            [f"- {x['kind']}: {x.get('company') or x.get('from')} ({x.get('subject')})" for x in good], "None.")
    section("Follow-ups due", "follow",
            [f"- {r.get('company')}, {r.get('title')} (applied {(r.get('submitted_at') or '')[:10]})" for r in fu], "None.")
    section("Closing soon", "closing",
            [f"- {r.get('company')}, {r.get('title')} (closes {r.get('closes_at', '')[:10]})" for r in cs], "None.")
    section("Needs you", "needs",
            [f"- {r.get('company')}, {r.get('title')}: {r.get('needs_you') or 'open the tab and finish it'}" for r in needs] +
            [f"- Setup answer left blank: {b}" for b in blanks],
            "Nothing.")
    return "\n".join(lines).rstrip() + "\n"


def short_summary(text: str) -> str:
    """A one-screen version of a digest for push channels: the count line and section heads with their first items."""
    out = []
    for line in text.splitlines():
        if line.startswith("# ") or line.startswith("## ") or line.startswith("- ") or (line and line[0].isdigit()):
            out.append(line.lstrip("# "))
    return "\n".join(out[:40])


def write_digest(text: str, today: date | None = None) -> Path:
    today = today or date.today()
    p = paths.me("digest", f"{today.isoformat()}.md")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return p


# ---------------------------------------------------------------- channels

class ChannelBlocked(RuntimeError):
    pass


def _post(url: str, data: bytes, headers: dict, opener=None) -> None:
    req = urllib.request.Request(url, data=data, headers={"User-Agent": "callback-notify", **headers}, method="POST")
    try:
        with (opener or urllib.request.urlopen)(req, timeout=15) as r:
            r.read()
    except urllib.error.HTTPError as e:
        if e.code in (401, 403, 404, 429):
            raise ChannelBlocked(f"refused with {e.code}; not retried") from e
        raise


def _json(obj) -> bytes:
    return json.dumps(obj).encode("utf-8")


def push_ntfy(title: str, message: str, opener=None, priority: str = "default") -> bool:
    topic = secret("CALLBACK_NTFY_TOPIC")
    if not topic:
        return False
    server = (secret("CALLBACK_NTFY_SERVER") or "https://ntfy.sh").rstrip("/")
    headers = {"Title": title[:200].encode("ascii", "replace").decode(), "Priority": priority}
    tok = secret("CALLBACK_NTFY_TOKEN")
    if tok:
        headers["Authorization"] = f"Bearer {tok}"
    _post(f"{server}/{topic}", message.encode("utf-8")[:LIMITS["ntfy"]], headers, opener)
    return True


def post_slack(title: str, message: str, opener=None) -> bool:
    url = secret("CALLBACK_SLACK_WEBHOOK")
    if not url:
        return False
    _post(url, _json({"text": f"*{title}*\n{message}"[:LIMITS["slack"]]}), {"Content-Type": "application/json"}, opener)
    return True


def post_discord(title: str, message: str, opener=None) -> bool:
    url = secret("CALLBACK_DISCORD_WEBHOOK")
    if not url:
        return False
    _post(url, _json({"content": f"**{title}**\n{message}"[:LIMITS["discord"]], "allowed_mentions": {"parse": []}}),
          {"Content-Type": "application/json"}, opener)
    return True


def post_telegram(title: str, message: str, opener=None) -> bool:
    tok, chat = secret("CALLBACK_TELEGRAM_TOKEN"), secret("CALLBACK_TELEGRAM_CHAT_ID")
    if not (tok and chat):
        return False
    _post(f"https://api.telegram.org/bot{tok}/sendMessage",
          _json({"chat_id": chat, "text": f"{title}\n\n{message}"[:LIMITS["telegram"]], "disable_web_page_preview": True}),
          {"Content-Type": "application/json"}, opener)
    return True


def email_self(subject: str, text: str, smtp_factory=None) -> bool:
    host, user, pw, to = (secret(k) for k in ("CALLBACK_SMTP_HOST", "CALLBACK_SMTP_USER", "CALLBACK_SMTP_PASSWORD", "CALLBACK_SMTP_TO"))
    if not (host and user and pw and to):
        return False
    msg = EmailMessage()
    msg["Subject"], msg["From"], msg["To"] = subject, user, to
    msg.set_content(text[:LIMITS["email"]])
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
    return True


MAC_NOTE = "on run argv\ndisplay notification (item 2 of argv) with title (item 1 of argv)\nend run"
WIN_NOTE = ("Add-Type -AssemblyName System.Windows.Forms, System.Drawing; $n = New-Object Windows.Forms.NotifyIcon; "
            "$n.Icon = [Drawing.SystemIcons]::Information; $n.Visible = $true; "
            "$n.ShowBalloonTip(10000, $env:CB_TITLE, $env:CB_TEXT, 'Info'); Start-Sleep 8; $n.Dispose()")


def desktop(title: str, message: str, opener=None, run=subprocess.run) -> bool:
    """A notification on this computer. The words travel as arguments or environment, never inside a script."""
    title, message = title[:80], " ".join(message.split())[:LIMITS["desktop"]]
    osname, env = platform.system(), None
    if os.environ.get("CALLBACK_SCREEN"):  # tests: see hidden.py
        cmd = [os.environ["CALLBACK_SCREEN"], "note", title, message]
    elif osname == "Darwin":
        cmd = ["/usr/bin/osascript", "-e", MAC_NOTE, title, message]
    elif osname == "Windows":
        cmd, env = ["powershell", "-NoProfile", "-STA", "-Command", WIN_NOTE], {**os.environ, "CB_TITLE": title, "CB_TEXT": message}
    elif shutil.which("notify-send"):
        from .keystore import _bus_env
        cmd, env = ["notify-send", "--app-name=Callback", "--", title, message], _bus_env()
    else:
        return False
    return run(cmd, capture_output=True, timeout=40, env=env).returncode == 0


SENDERS = {"desktop": desktop, "ntfy": push_ntfy, "slack": post_slack, "discord": post_discord, "telegram": post_telegram}


def in_quiet_hours(now: datetime, quiet: str | None) -> bool:
    """quiet like "21:00-07:30". Empty means never quiet."""
    if not quiet or "-" not in str(quiet):
        return False
    try:
        a, b = (datetime.strptime(x.strip(), "%H:%M").time() for x in str(quiet).split("-", 1))
    except ValueError:
        return False
    t = now.time()
    return (a <= t < b) if a < b else (t >= a or t < b)


def send(title: str, text: str, channels: list[str] | None = None, quiet: str | None = None, urgent: bool = False,
         now: datetime | None = None, opener=None, smtp_factory=None) -> dict:
    """Send to the person's own channels. Returns {channel: True | False (not set up) | "failed: ..." | "held: ..."}.

    In quiet hours nothing is pushed unless urgent; the digest file still holds everything.
    """
    done: dict = {"file": True}
    if not urgent and in_quiet_hours(now or datetime.now(), quiet):
        for ch in channels or []:
            c = ALIASES.get(str(ch).lower())
            if c and c != "file":
                done[c] = "held: quiet hours"
        return done
    for ch in channels or []:
        c = ALIASES.get(str(ch).strip().lower())
        if not c:
            done[str(ch)] = "unknown channel"
            continue
        if c == "file":
            continue
        try:
            if c == "email":
                done[c] = email_self(title, text, smtp_factory)
            else:
                body = short_summary(text) if c in ("ntfy", "discord", "telegram") and len(text) > LIMITS[c] else text
                done[c] = SENDERS[c](title, body, opener)
        except ChannelBlocked as e:
            done[c] = f"failed: {e}"
        except Exception as e:  # noqa: BLE001
            done[c] = f"failed: {type(e).__name__}"
    return done


def dry_run(text: str, channels: list[str] | None = None, quiet: str | None = None, now: datetime | None = None) -> list[list[str]]:
    """What send() would do, without sending: one row per channel (channel, set up, would send)."""
    st = setup_status()
    rows = [["file", "yes", "the digest file (already written)"]]
    held = in_quiet_hours(now or datetime.now(), quiet)
    for ch in channels or []:
        c = ALIASES.get(str(ch).strip().lower())
        if not c:
            rows.append([str(ch), "no", "unknown channel"])
            continue
        if c == "file":
            continue
        ready = st.get(c) == "ready"
        body = short_summary(text) if c in LIMITS and len(text) > LIMITS[c] else text
        what = "nothing (quiet hours)" if held else (f"{len(body)} characters" if ready else "nothing (not set up)")
        rows.append([c, "yes" if ready else "no", what])
    return rows


def send_test(channels: list[str], opener=None, smtp_factory=None) -> dict:
    """One short test message to each channel, for setup."""
    return send("Callback test", "This is a test from Callback. If you can read it, alerts work here.", channels,
                urgent=True, opener=opener, smtp_factory=smtp_factory)


def setup_status() -> dict:
    """Which channels have their settings present (names only, never values)."""
    need = {"ntfy": ["CALLBACK_NTFY_TOPIC"], "email": ["CALLBACK_SMTP_HOST", "CALLBACK_SMTP_USER", "CALLBACK_SMTP_PASSWORD", "CALLBACK_SMTP_TO"],
            "slack": ["CALLBACK_SLACK_WEBHOOK"], "discord": ["CALLBACK_DISCORD_WEBHOOK"],
            "telegram": ["CALLBACK_TELEGRAM_TOKEN", "CALLBACK_TELEGRAM_CHAT_ID"]}
    out = {"desktop": "ready" if platform.system() in ("Darwin", "Windows") or shutil.which("notify-send") else "missing notify-send"}
    return {**out, **{c: ("ready" if all(secret(k) for k in ks) else "missing " + ", ".join(k for k in ks if not secret(k)))
            for c, ks in need.items()}}


def alert_replies(results: list[dict], channels: list[str], quiet: str | None = None, opener=None, now: datetime | None = None) -> dict | None:
    """Push right away when the inbox sweep found a positive reply (interview, offer, assessment, request)."""
    good = [r for r in results if r.get("kind") in POSITIVE and r.get("id") and not r.get("caution") and r.get("new", True)]
    if not good:
        return None
    # the employer's name from the person's own list; never words from the email, which anyone can write
    lines = [f"- {r['kind']}: {r.get('company') or 'an employer'}" for r in good]
    return send(f"Callback: {len(good)} repl{'y' if len(good) == 1 else 'ies'} need{'s' if len(good) == 1 else ''} you", "\n".join(lines), channels,
                quiet=quiet, urgent=any(r["kind"] in ("interview", "offer") for r in good), opener=opener, now=now)
