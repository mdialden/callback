"""A local HTML dashboard (me/dashboard.html).

One file, inline CSS, no scripts, no fonts or images from the network; it opens in any browser, on a phone, and
prints. Shows: what needs the person, today's matches, follow-ups due, the pipeline by status, weekly pace against
their goal, reply rate by role family (a rate is shown only for buckets with at least min_n matured applications),
and every open application.
"""
from __future__ import annotations

import html
import json
from datetime import date
from pathlib import Path

from . import paths
from .notify import due_follow_ups
from .tools import reply_rates, status_counts, weekly_counts

PIPELINE = ["found", "shortlisted", "packed", "filled", "ready", "needs_you", "submitted", "confirmed", "replied",
            "interview", "offer", "accepted", "rejected", "withdrawn", "skipped", "blocked", "closed"]
STATUS_ORDER = ["needs_you", "ready", "packed", "submitted", "confirmed", "interview", "offer", "found", "blocked",
                "rejected", "withdrawn", "closed"]
LABEL = {"found": "Found", "shortlisted": "Shortlisted", "packed": "Pack made", "filled": "Form filled",
         "ready": "Ready to send", "needs_you": "Needs you", "submitted": "Sent", "confirmed": "Confirmed",
         "replied": "Replied", "interview": "Interview", "offer": "Offer", "accepted": "Accepted",
         "rejected": "Not this time", "withdrawn": "Withdrawn", "skipped": "Skipped", "blocked": "Blocked", "closed": "Closed"}
TONE = {"needs_you": "warn", "blocked": "warn", "ready": "go", "confirmed": "good", "interview": "good", "offer": "good",
        "accepted": "good", "rejected": "mute", "withdrawn": "mute", "skipped": "mute", "closed": "mute"}
ENDED = ("rejected", "withdrawn", "skipped", "closed", "accepted")

CSS = """
:root{--bg:#f5f6f8;--card:#fff;--ink:#17202b;--soft:#5a6575;--line:#e2e6eb;--brand:#173a5e;--accent:#2563a8;
--warn:#b45309;--warnbg:#fef3e2;--good:#15803d;--goodbg:#e8f6ec;--go:#1d4ed8;--gobg:#e8efff;--mutebg:#eef0f3;--bar:#2563a8}
@media (prefers-color-scheme:dark){:root{--bg:#0f141a;--card:#171e27;--ink:#e6ebf1;--soft:#9aa6b4;--line:#263140;
--brand:#0b2440;--accent:#7fb2ee;--warn:#f0a54a;--warnbg:#33240f;--good:#5fd08a;--goodbg:#12301d;--go:#8fb2ff;--gobg:#16213a;
--mutebg:#222b36;--bar:#5d97dc}}
*{box-sizing:border-box}
body{font:15px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Helvetica,Arial,sans-serif;margin:0;background:var(--bg);color:var(--ink)}
header{background:var(--brand);color:#fff;padding:22px 28px}
header .in{max-width:1180px;margin:0 auto;display:flex;flex-wrap:wrap;justify-content:space-between;align-items:flex-end;gap:8px}
header h1{margin:0;font-size:21px;font-weight:650;letter-spacing:.2px}header p{margin:2px 0 0;opacity:.82;font-size:14px}
main{max-width:1180px;margin:0 auto;padding:20px 28px 40px}
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px;margin-bottom:18px}
.kpi{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:14px 16px}
.kpi b{display:block;font-size:26px;font-weight:650;line-height:1.15;font-variant-numeric:tabular-nums}
.kpi span{color:var(--soft);font-size:13px}.kpi.warn{border-color:var(--warn);background:var(--warnbg)}
.kpi.good{border-color:var(--good)}
.grid{display:grid;grid-template-columns:1fr 1fr;gap:16px;align-items:start}@media (max-width:820px){.grid{grid-template-columns:1fr}}
section{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:16px 18px;margin-bottom:16px;min-width:0}
h2{font-size:15px;margin:0 0 12px;font-weight:650;display:flex;justify-content:space-between;gap:8px}
h2 small{font-weight:400;color:var(--soft);font-size:12.5px}
.scroll{overflow-x:auto}table{border-collapse:collapse;width:100%}
th,td{text-align:left;padding:7px 8px;border-bottom:1px solid var(--line);vertical-align:top}
th{font-size:11.5px;color:var(--soft);text-transform:uppercase;letter-spacing:.4px;font-weight:600}
td.n,th.n{text-align:right;font-variant-numeric:tabular-nums}td.d{white-space:nowrap}tr:last-child td{border-bottom:0}
.empty{color:var(--soft);margin:4px 0}a{color:var(--accent);text-decoration:none}a:hover{text-decoration:underline}
.pill{display:inline-block;padding:1px 9px;border-radius:999px;background:var(--mutebg);font-size:12px;white-space:nowrap}
.pill.warn{background:var(--warnbg);color:var(--warn)}.pill.good{background:var(--goodbg);color:var(--good)}
.pill.go{background:var(--gobg);color:var(--go)}.pill.mute{opacity:.75}
.bars{display:grid;grid-template-columns:max-content 1fr max-content;gap:6px 10px;align-items:center;font-size:13.5px}
.track{background:var(--mutebg);border-radius:4px;height:12px;overflow:hidden}
.fill{background:var(--bar);height:100%;border-radius:4px}.fill.warn{background:var(--warn)}.fill.good{background:var(--good)}
.weeks{display:flex;align-items:flex-end;gap:8px;height:130px;padding-top:18px;position:relative}
.wk{flex:1;display:flex;flex-direction:column;align-items:center;justify-content:flex-end;height:100%;font-size:11.5px;color:var(--soft)}
.col{width:100%;max-width:42px;background:var(--bar);border-radius:4px 4px 0 0;min-height:2px;position:relative}
.col.met{background:var(--good)}.col i{position:absolute;top:-17px;left:0;right:0;text-align:center;font-style:normal;color:var(--ink);font-size:12px}
.goal{position:absolute;left:0;right:0;border-top:2px dashed var(--warn)}
.legend{font-size:12.5px;color:var(--soft);margin-top:8px}
.note{font-size:12.5px;color:var(--soft);margin:10px 0 0}
.todo{list-style:none;margin:0;padding:0;display:grid;gap:8px}
.todo li{display:grid;grid-template-columns:110px 1fr;gap:10px;align-items:start;padding:8px 0;border-bottom:1px solid var(--line)}
.todo li:last-child{border-bottom:0}.todo b{display:block;font-weight:550}
.todo code{display:block;margin-top:3px;font:12.5px/1.4 ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;color:var(--soft);word-break:break-word}
@media (max-width:520px){.todo li{grid-template-columns:1fr}}
footer{color:var(--soft);font-size:12px;text-align:center;padding:8px}
@media print{body{background:#fff}header{background:#fff;color:#000;border-bottom:2px solid #000}section,.kpi{break-inside:avoid}}
"""


def e(s) -> str:
    return html.escape(str(s if s is not None else ""))


def _pill(status: str) -> str:
    return f"<span class=\"pill {TONE.get(status, '')}\">{e(LABEL.get(status, status))}</span>"


def _table(rows: list[dict], cols: list[tuple[str, str]], empty: str) -> str:
    if not rows:
        return f"<p class=empty>{e(empty)}</p>"
    num = {"fit_score", "id", "sent", "matured", "replies"}
    head = "".join(f"<th{' class=n' if k in num else ''}>{e(h)}</th>" for h, k in cols)
    body = []
    for r in rows:
        cells = []
        for _, k in cols:
            v = r.get(k, "")
            link = r.get("apply_route") or r.get("url")
            if k == "title" and link and str(link).startswith(("http://", "https://", "mailto:")):
                v = f"<a href=\"{e(link)}\" rel=\"noopener noreferrer\">{e(v)}</a>"
            elif k == "status":
                v = _pill(v)
            elif k in ("submitted_at", "follow_up_at", "posted_at", "closes_at"):
                v = e(str(v)[:10])
            else:
                v = e(v)
            cls = " class=n" if k in num else " class=d" if k in ("submitted_at", "follow_up_at", "posted_at", "closes_at") else ""
            cells.append(f"<td{cls}>{v}</td>")
        body.append("<tr>" + "".join(cells) + "</tr>")
    return f"<div class=scroll><table><tr>{head}</tr>{''.join(body)}</table></div>"


def _pipeline(rows: list[dict]) -> str:
    c = status_counts(rows)
    present = [s for s in PIPELINE if c.get(s)] + sorted(s for s in c if s not in PIPELINE)
    if not present:
        return "<p class=empty>No applications yet.</p>"
    top = max(c.values())
    out = []
    for s in present:
        w = round(100 * c[s] / top)
        tone = {"warn": "warn", "good": "good"}.get(TONE.get(s, ""), "")
        out.append(f"<span>{_pill(s)}</span><div class=track><div class=\"fill {tone}\" style=\"width:{w}%\"></div></div>"
                   f"<b class=n>{c[s]}</b>")
    return f"<div class=bars>{''.join(out)}</div>"


def _weeks(rows: list[dict], goal: int, today: date) -> str:
    wk = weekly_counts(rows, today, 8)
    top = max([w["sent"] for w in wk] + [goal, 1])
    cols = []
    for w in wk:
        h = round(100 * w["sent"] / top)
        d = date.fromisoformat(w["week"])
        cols.append(f"<div class=wk><div class=\"col{' met' if goal and w['sent'] >= goal else ''}\" style=\"height:{h}%\">"
                    f"<i>{w['sent']}</i></div>{d.strftime('%d %b')}</div>")
    goal_line = f"<div class=goal style=\"bottom:{round(100 * goal / top)}%\"></div>" if goal else ""
    this = wk[-1]["sent"]
    return (f"<div class=weeks>{goal_line}{''.join(cols)}</div>"
            f"<p class=legend>Applications sent per week, Monday start. Dashed line: your goal of {goal} a week. "
            f"This week: {this} of {goal}.</p>")


def _rates(rows: list[dict], today: date, mature_days: int, min_n: int) -> str:
    res = reply_rates(rows, "family", today, mature_days, min_n)
    if not res["sent"]:
        return "<p class=empty>Nothing sent yet.</p>"
    trs = []
    for b in res["buckets"]:
        rate = f"{b['rate']:.0%}" if b["mature_enough"] and b["rate"] is not None else "too early"
        call = b["steer"] if b["mature_enough"] else f"{b['matured']} of {min_n} needed"
        trs.append(f"<tr><td>{e(b['bucket'])}</td><td class=n>{b['sent']}</td><td class=n>{b['matured']}</td>"
                   f"<td class=n>{b['replies'] if b['mature_enough'] else ''}</td><td class=n>{e(rate)}</td><td>{e(call)}</td></tr>")
    overall = (f"Overall reply rate on {res['matured']} matured: {res['rate']:.0%}." if res["matured"] >= min_n and res["rate"] is not None
               else f"{res['matured']} matured so far; rates show once a group reaches {min_n}.")
    return (f"<div class=scroll><table><tr><th>Role family</th><th class=n>Sent</th><th class=n>Matured</th><th class=n>Replies</th>"
            f"<th class=n>Rate</th><th>Call</th></tr>{''.join(trs)}</table></div>"
            f"<p class=note>Matured means sent at least {mature_days} business days ago. {overall}</p>")


def _what_works(rows: list[dict], events: list[dict] | None, today: date, mature_days: int, min_n: int) -> str:
    """Reply and interview rates by resume variant, route, source and lane, with grow / cut calls only on enough data."""
    from .tools import DIMS, measure_data
    d = measure_data(rows, events, mature_days, min_n, today)
    if not d["sent"]:
        return ""
    labels = dict(DIMS)
    blocks = []
    for dim in ("resume_variant", "route", "source", "lane"):
        res = d["dims"].get(dim)
        if not res:
            continue
        trs = []
        for b in res["buckets"][:8]:
            ok = b["mature_enough"]
            rate = f"{b['rate']:.0%}" if ok and b["rate"] is not None else "too early"
            call = b["steer"] if ok else f"{b['matured']} of {min_n} needed"
            trs.append(f"<tr><td>{e(b['bucket'])}</td><td class=n>{b['sent']}</td><td class=n>{b['matured']}</td>"
                       f"<td class=n>{e(rate)}</td><td class=n>{b['positive'] if ok else ''}</td><td>{e(call)}</td></tr>")
        blocks.append(f"<section><h2>By {e(labels[dim])}</h2><div class=scroll><table><tr><th>Group</th><th class=n>Sent</th>"
                      f"<th class=n>Matured</th><th class=n>Rate</th><th class=n>Interviews</th><th>Call</th></tr>{''.join(trs)}</table></div></section>")
    if not blocks:
        return ""
    note = (f"Interviews: {d['positive']} of {d['matured']} matured." if d["matured"] >= min_n
            else f"Small sample: {d['matured']} matured. Rates show once a group reaches {min_n}.")
    return f"<div class=grid>{''.join(blocks)}</div><p class=note>{e(note)}</p>"


def _more(items: list, cap: int) -> str:
    return f"oldest {cap} of {len(items)}" if len(items) > cap else ""


def _todo(items: list[dict] | None) -> str:
    if not items:
        return ""
    lis = []
    for it in items[:12]:
        tone = {"Needs you": "warn", "Due": "warn", "Ready to send": "go", "Approve": "go"}.get(it.get("Area"), "")
        lis.append(f"<li><span class=\"pill {tone}\">{e(it.get('Area'))}</span><div><b>{e(it.get('Item'))}</b>"
                   f"<code>{e(it.get('Do this'))}</code></div></li>")
    more = f"<p class=note>{len(items) - 12} more: run python3 -m callback status</p>" if len(items) > 12 else ""
    return (f"<section><h2>Next steps <small>{len(items)} open, in order</small></h2><ol class=todo>{''.join(lis)}</ol>"
            f"{more}</section>")


def _pay(j: dict) -> str:
    if j.get("pay"):
        return str(j["pay"])
    lo, hi = j.get("pay_min"), j.get("pay_max")
    if not lo and not hi:
        return ""
    cur = j.get("currency") or ""
    unit = {"yearly": "/yr", "year": "/yr", "hourly": "/h", "hour": "/h"}.get(str(j.get("pay_unit") or "").lower(), "")

    def f(v):
        try:
            v = float(v)
        except (TypeError, ValueError):
            return str(v)
        return f"{v / 1000:.0f}k" if v >= 1000 else f"{v:g}"
    rng = f(lo) if lo and (not hi or lo == hi) else f"{f(lo)}-{f(hi)}" if lo else f(hi)
    return f"{cur} {rng}{unit}".strip()


def render(rows: list[dict], matches: list[dict] | None = None, name: str = "", today: date | None = None,
           goal_per_week: int = 5, mature_days: int = 10, min_n: int = 20, follow_days: int = 7,
           todo: list[dict] | None = None, events: list[dict] | None = None) -> str:
    today = today or date.today()
    counts = status_counts(rows)
    needs = [r for r in rows if r.get("status") == "needs_you" or (r.get("needs_you") and r.get("status") not in ENDED)]
    fu = due_follow_ups(rows, today, follow_days)
    active = sorted([r for r in rows if r.get("status") not in ENDED],
                    key=lambda r: (STATUS_ORDER.index(r.get("status")) if r.get("status") in STATUS_ORDER else 99,
                                   r.get("company", "")))
    m = [{**j, "pay": _pay(j)} for j in sorted(matches or [], key=lambda j: -float(j.get("fit_score") or 0))]
    wk = weekly_counts(rows, today, 1)[0]
    sent_total = sum(counts.get(s, 0) for s in ("submitted", "confirmed", "replied", "interview", "offer", "accepted", "rejected"))
    verified = sum(1 for r in rows if r.get("verified") == "yes")
    kpis = [
        (len(needs), "Need you", "warn" if needs else ""),
        (f"{wk['sent']}/{goal_per_week}", "Sent this week", "good" if wk["sent"] >= goal_per_week else ""),
        (len(m), "New matches", ""),
        (len(fu), "Follow-ups due", "warn" if fu else ""),
        (f"{verified}/{sent_total}", "Sent with proof", ""),
        (counts.get("interview", 0) + counts.get("offer", 0), "Interviews and offers", "good" if counts.get("interview") or counts.get("offer") else ""),
    ]
    kpi_html = "".join(f"<div class=\"kpi {c}\"><b>{e(v)}</b><span>{e(t)}</span></div>" for v, t, c in kpis)
    return f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex"><title>Callback dashboard</title><style>{CSS}</style></head><body>
<header><div class=in><div><h1>Callback{', ' + e(name) if name else ''}</h1><p>{today.strftime('%A %d %B %Y')}</p></div>
<p>{len(rows)} roles tracked, {len(active)} open</p></div></header>
<main>
<div class=kpis>{kpi_html}</div>
{_todo(todo)}
<section><h2>Needs you <small>answers or steps only you can do</small></h2>{_table(needs, [('#', 'id'), ('Employer', 'company'), ('Role', 'title'), ('What is left', 'needs_you'), ('Status', 'status')], 'Nothing waiting on you.')}</section>
<section><h2>Today's matches <small>best fit first</small></h2>{_table(m[:15], [('Fit', 'fit_score'), ('Employer', 'company'), ('Role', 'title'), ('Place', 'location'), ('Pay', 'pay'), ('Posted', 'posted_at'), ('Closes', 'closes_at')], 'No new matches today. Run search.')}</section>
<div class=grid>
<section><h2>Follow-ups due <small>{_more(fu, 10)}</small></h2>{_table(sorted(fu, key=lambda r: r.get('follow_up_at', ''))[:10], [('Employer', 'company'), ('Role', 'title'), ('Sent', 'submitted_at'), ('Due', 'follow_up_at')], 'No follow-ups due.')}</section>
<section><h2>Pipeline <small>by status</small></h2>{_pipeline(rows)}</section>
</div>
<div class=grid>
<section><h2>Weekly pace</h2>{_weeks(rows, goal_per_week, today)}</section>
<section><h2>Reply rate by role family</h2>{_rates(rows, today, mature_days, min_n)}</section>
</div>
{_what_works(rows, events, today, mature_days, min_n)}
<section><h2>Open applications</h2>{_table(active, [('#', 'id'), ('Employer', 'company'), ('Role', 'title'), ('Fit', 'fit_score'), ('Status', 'status'), ('Sent', 'submitted_at'), ('Proof', 'evidence_ref')], 'No open applications.')}</section>
</main><footer>Made by Callback from your own files. Nothing on this page was sent anywhere.</footer></body></html>
"""


def settings_from(answers: dict | None, policy: dict | None) -> dict:
    """render() keyword arguments from answers.yaml and policy.yaml."""
    from .tools import weekly_goal
    a, p = answers or {}, policy or {}
    m = p.get("measure") or {}
    pref = a.get("preferences") or {}

    def num(v, d):
        try:
            return int(str(v).strip())
        except (TypeError, ValueError):
            return d

    return {"goal_per_week": weekly_goal(a), "mature_days": num(m.get("mature_business_days"), 10),
            "min_n": num(m.get("min_n_to_steer"), 20), "follow_days": num(pref.get("follow_up_days"), 7)}


def write(rows: list[dict], matches: list[dict] | None = None, name: str = "", path: Path | None = None, **kw) -> Path:
    p = Path(path) if path else paths.me("dashboard.html")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(render(rows, matches, name, **kw), encoding="utf-8")
    return p


def latest_matches() -> list[dict]:
    runs = sorted(paths.me("runs").glob("*/selected.json")) if paths.me("runs").is_dir() else []
    return json.loads(runs[-1].read_text()) if runs else []
