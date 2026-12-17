"""One tracker schema, several backends: CSV (default, me/tracker.csv), SQLite, and stubs for Google
Sheets and Notion that export a CSV the person imports (live sync needs their own connection).

Statuses: found, packed, ready, submitted, confirmed, blocked, needs_you, interview, offer, rejected,
withdrawn, closed. `confirmed` needs proof (a confirmation page or email); a person saying "I sent it"
without proof is `submitted`.
"""
from __future__ import annotations

import csv
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from . import paths
from .dedupe import key as dkey

COLUMNS = ("id,dedupe_key,company,title,url,apply_route,ats,source,lane,location,mode,country,posted_at,closes_at,pay_min,pay_max,"
           "currency,pay_unit,fit_score,fit_reasons,tier,family,resume_file,cover_file,resume_variant,ats_score,keyword_coverage,"
           "status,submitted_at,submitted_via,verified,evidence_kind,evidence_ref,follow_up_at,reply_at,reply_kind,contact,"
           "needs_you,account_secret_name,notes").split(",")
EVENT_COLUMNS = ["at", "id", "event", "detail"]
STATUSES = ("found", "packed", "ready", "submitted", "confirmed", "blocked", "needs_you", "interview", "offer",
            "rejected", "withdrawn", "closed")


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def row_from_job(job: dict) -> dict:
    r = {c: "" for c in COLUMNS}
    r.update({"company": job.get("company", ""), "title": job.get("title", ""), "url": job.get("url", ""),
              "apply_route": job.get("apply_url") or job.get("url", ""), "ats": job.get("ats", ""), "source": job.get("source", ""),
              "lane": job.get("lane") or "", "location": job.get("location", ""),
              "mode": "remote" if job.get("remote") else "", "country": job.get("country") or "",
              "posted_at": job.get("posted_at") or "", "closes_at": job.get("closes_at") or "",
              "fit_score": job.get("fit_score", ""), "fit_reasons": "; ".join(job.get("fit_reasons") or []),
              "tier": job.get("tier", ""), "status": "found", "verified": "no", "notes": job.get("pay") or ""})
    r["dedupe_key"] = job.get("dedupe_key") or dkey(r["company"], r["title"])
    return r


class CsvTracker:
    def __init__(self, path: Path | None = None):
        self.path = path or paths.me("tracker.csv")
        self.events_path = self.path.with_name("tracker-events.csv")

    def rows(self) -> list[dict]:
        if not self.path.is_file():
            return []
        with self.path.open(newline="", encoding="utf-8") as f:
            return [dict(r) for r in csv.DictReader(f)]

    def _write(self, rows: list[dict]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        with tmp.open("w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=COLUMNS, extrasaction="ignore")
            w.writeheader()
            for r in rows:
                w.writerow({c: r.get(c, "") for c in COLUMNS})
        tmp.replace(self.path)

    def event(self, rid: str, event: str, detail: str = "") -> None:
        new = not self.events_path.is_file() or self.events_path.stat().st_size == 0
        with self.events_path.open("a", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            if new:
                w.writerow(EVENT_COLUMNS)
            w.writerow([now(), rid, event, detail])

    def events(self) -> list[dict]:
        if not self.events_path.is_file():
            return []
        with self.events_path.open(newline="", encoding="utf-8") as f:
            return [dict(r) for r in csv.DictReader(f)]

    def next_id(self, rows: list[dict]) -> str:
        n = max([int(r["id"]) for r in rows if str(r.get("id", "")).isdigit()] + [0]) + 1
        return str(n)

    def add(self, jobs: list[dict]) -> list[dict]:
        rows = self.rows()
        have = {r.get("dedupe_key") for r in rows}
        added = []
        for j in jobs:
            r = row_from_job(j)
            if r["dedupe_key"] in have:
                continue
            r["id"] = self.next_id(rows)
            rows.append(r)
            have.add(r["dedupe_key"])
            added.append(r)
            self.event(r["id"], "found", f"{r['company']} | {r['title']}")
        self._write(rows)
        return added

    def get(self, rid: str) -> dict | None:
        return next((r for r in self.rows() if r.get("id") == str(rid)), None)

    def update(self, rid: str, **changes) -> dict:
        rows = self.rows()
        for r in rows:
            if r.get("id") == str(rid):
                if "status" in changes and changes["status"] not in STATUSES:
                    raise ValueError(f"unknown status {changes['status']!r}; use one of {', '.join(STATUSES)}")
                if changes.get("status") == "confirmed" and not (changes.get("evidence_ref") or r.get("evidence_ref")):
                    raise ValueError("confirmed needs proof: pass the confirmation email subject or page as evidence")
                r.update({k: ("" if v is None else str(v)) for k, v in changes.items()})
                if changes.get("status") == "confirmed":
                    r["verified"] = "yes"
                self._write(rows)
                self.event(r["id"], changes.get("status", "update"), json.dumps({k: str(v) for k, v in changes.items()})[:300])
                return r
        raise KeyError(f"no tracker row with id {rid}")


class SqliteTracker(CsvTracker):
    """Same API, stored in me/tracker.sqlite."""

    def __init__(self, path: Path | None = None):
        self.db = path or paths.me("tracker.sqlite")
        self.db.parent.mkdir(parents=True, exist_ok=True)
        self.path = self.db
        self.events_path = self.db.with_name("tracker-events.csv")
        with sqlite3.connect(self.db) as c:
            c.execute(f"CREATE TABLE IF NOT EXISTS apps ({', '.join(col + ' TEXT' for col in COLUMNS)})")

    def rows(self) -> list[dict]:
        with sqlite3.connect(self.db) as c:
            c.row_factory = sqlite3.Row
            return [dict(r) for r in c.execute("SELECT * FROM apps ORDER BY CAST(id AS INTEGER)")]

    def _write(self, rows: list[dict]) -> None:
        with sqlite3.connect(self.db) as c:
            c.execute("DELETE FROM apps")
            c.executemany(f"INSERT INTO apps VALUES ({', '.join('?' for _ in COLUMNS)})",
                          [[str(r.get(col, "") or "") for col in COLUMNS] for r in rows])


def export_csv(rows: list[dict], path: Path) -> Path:
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow(r)
    return path


def open_tracker(kind: str | None = None):
    """kind from answers.yaml `tracker` (csv | sqlite | google sheets | notion | ...). Sheets and Notion keep a
    local CSV as the source of truth and export it for import; live sync needs their own connection (L3 or a connector)."""
    k = (kind or "csv").lower()
    if "sqlite" in k or "database" in k:
        return SqliteTracker()
    return CsvTracker()
