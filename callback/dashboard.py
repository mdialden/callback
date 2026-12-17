"""A local HTML dashboard (me/dashboard.html): today's matches, applications by status, needs-you,
follow-ups due. One file, no scripts, no network; opens in any browser."""
from __future__ import annotations

import html
import json
from datetime import date
from pathlib import Path

from . import paths
from .notify import due_follow_ups
from .tools import status_counts

STATUS_ORDER = ["needs_you", "ready", "packed", "submitted", "confirmed", "interview", "offer", "found", "blocked",
                "rejected", "withdrawn", "closed"]
LABEL = {"needs_you": "Needs you", "ready": "Ready to send", "packed": "Pack made", "submitted": "Sent",
         "confirmed": "Confirmed", "interview": "Interview", "offer": "Offer", "found": "Found", "blocked": "Blocked",
         "rejected": "Not this time", "withdrawn": "Withdrawn", "closed": "Closed"}

CSS = """
body{font:15px/1.45 -apple-system,Segoe UI,Roboto,Arial,sans-serif;margin:0;background:#f6f7f9;color:#1c2430}
header{background:#12324f;color:#fff;padding:18px 28px}header h1{margin:0;font-size:20px}header p{margin:4px 0 0;opacity:.8}
main{max-width:1100px;margin:0 auto;padding:20px 28px}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(130px,1fr));gap:10px;margin-bottom:20px}
.card{background:#fff;border:1px solid #dfe3e8;border-radius:8px;padding:12px}.card b{display:block;font-size:24px}
.card span{color:#5b6573;font-size:13px}.card.hot{border-color:#d97706}
section{background:#fff;border:1px solid #dfe3e8;border-radius:8px;padding:14px 16px;margin-bottom:16px}
h2{font-size:16px;margin:0 0 10px}table{border-collapse:collapse;width:100%}
th,td{text-align:left;padding:6px 8px;border-bottom:1px solid #eef0f3;vertical-align:top}th{font-size:12px;color:#5b6573;text-transform:uppercase}
.empty{color:#5b6573}a{color:#12538a}.pill{display:inline-block;padding:1px 8px;border-radius:10px;background:#eef2f6;font-size:12px}
"""


def e(s) -> str:
    return html.escape(str(s or ""))


def _table(rows: list[dict], cols: list[tuple[str, str]], empty: str) -> str:
    if not rows:
        return f"<p class=empty>{e(empty)}</p>"
    head = "".join(f"<th>{e(h)}</th>" for h, _ in cols)
    body = ""
    for r in rows:
        cells = []
        for _, k in cols:
            v = r.get(k, "")
            if k in ("title",) and (r.get("url") or r.get("apply_route")):
                v = f"<a href=\"{e(r.get('apply_route') or r.get('url'))}\">{e(v)}</a>"
            elif k == "status":
                v = f"<span class=pill>{e(LABEL.get(v, v))}</span>"
            else:
                v = e(v)
            cells.append(f"<td>{v}</td>")
        body += "<tr>" + "".join(cells) + "</tr>"
    return f"<table><tr>{head}</tr>{body}</table>"


def render(rows: list[dict], matches: list[dict] | None = None, name: str = "", today: date | None = None) -> str:
    today = today or date.today()
    counts = status_counts(rows)
    cards = "".join(f"<div class=\"card{' hot' if s == 'needs_you' and counts[s] else ''}\"><b>{counts.get(s, 0)}</b><span>{LABEL[s]}</span></div>"
                    for s in STATUS_ORDER[:8])
    needs = [r for r in rows if r.get("status") == "needs_you" or r.get("needs_you")]
    fu = due_follow_ups(rows, today)
    active = sorted([r for r in rows if r.get("status") not in ("rejected", "withdrawn", "closed")],
                    key=lambda r: (STATUS_ORDER.index(r.get("status")) if r.get("status") in STATUS_ORDER else 99, r.get("company", "")))
    m = matches or []
    return f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Callback dashboard</title><style>{CSS}</style></head><body>
<header><h1>Callback{', ' + e(name) if name else ''}</h1><p>{today.strftime('%A %d %B %Y')} · {len(rows)} roles tracked</p></header>
<main>
<div class=cards>{cards}</div>
<section><h2>Needs you</h2>{_table(needs, [('Employer','company'),('Role','title'),('What is left','needs_you'),('Status','status')], 'Nothing waiting on you.')}</section>
<section><h2>Today's matches</h2>{_table(m[:15], [('Fit','fit_score'),('Employer','company'),('Role','title'),('Place','location'),('Pay','pay'),('Posted','posted_at')], 'No new matches today. Run /search.')}</section>
<section><h2>Follow-ups due</h2>{_table(fu, [('Employer','company'),('Role','title'),('Sent','submitted_at'),('Due','follow_up_at')], 'No follow-ups due.')}</section>
<section><h2>Applications</h2>{_table(active, [('#','id'),('Employer','company'),('Role','title'),('Fit','fit_score'),('Status','status'),('Proof','evidence_ref')], 'No applications yet.')}</section>
</main></body></html>
"""


def write(rows: list[dict], matches: list[dict] | None = None, name: str = "") -> Path:
    p = paths.me("dashboard.html")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(render(rows, matches, name), encoding="utf-8")
    return p


def latest_matches() -> list[dict]:
    runs = sorted(paths.me("runs").glob("*/selected.json")) if paths.me("runs").is_dir() else []
    return json.loads(runs[-1].read_text()) if runs else []
