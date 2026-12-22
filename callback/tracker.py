"""One tracker schema (PLAN.md section 5), several backends.

Local backends hold the rows (they are the source of truth):
  CsvTracker      me/tracker.csv + me/tracker-events.csv            (default, stdlib)
  SqliteTracker   me/tracker.sqlite, tables applications + events   (stdlib, unique dedupe_key)
  ExcelTracker    me/tracker.xlsx, tabs applications + events       (openpyxl if installed, else a stdlib writer)

Remote targets mirror the local rows, idempotently, keyed by dedupe_key:
  GoogleSheetsSync  (gspread, optional)   NotionSync (REST, stdlib)   AirtableSync (REST, stdlib)
  export_json / import_json for a chat artifact tracker.

Rules kept here so every backend behaves the same:
- one row per role: rows are looked up by dedupe_key before adding; repeats update, never duplicate;
- every change is an event (application_id, at, kind, detail);
- `verified = yes` and status `confirmed` need proof: an evidence_ref (confirmation email subject or page) and a
  proof kind. "I sent it" without proof stays `submitted`, verified no;
- upserts from search never touch status, proof, documents or follow-up fields;
- tokens are read from environment variables by name and never printed or stored in the tracker.
"""
from __future__ import annotations

import csv
import hashlib
import json
import os
import re
import sqlite3
import zipfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable
from xml.sax.saxutils import escape as xml_escape

from . import paths
from .dedupe import key as dkey, norm_company

COLUMNS = ("id,dedupe_key,company,title,url,apply_route,ats,source,lane,location,mode,country,posted_at,closes_at,pay_min,pay_max,"
           "currency,pay_unit,fit_score,fit_reasons,tier,family,resume_file,cover_file,resume_variant,ats_score,keyword_coverage,"
           "status,submitted_at,submitted_via,verified,evidence_kind,evidence_ref,follow_up_at,reply_at,reply_kind,contact,"
           "needs_you,account_secret_name,notes").split(",")
EVENT_COLUMNS = ["application_id", "at", "kind", "detail"]
LEGACY_EVENT_COLUMNS = ["at", "id", "event", "detail"]

# Pipeline order (PLAN section 5) plus the working states the CLI uses (ready, needs_you, closed).
STATUSES = ("found", "shortlisted", "packed", "filled", "ready", "needs_you", "submitted", "confirmed", "replied",
            "interview", "offer", "accepted", "rejected", "withdrawn", "skipped", "blocked", "closed", "outside_area")
OUTSIDE = "outside_area"  # an untouched pick from before the search moved (area.py); it comes back with the search
ACTIVE = ("found", "shortlisted", "packed", "filled", "ready", "needs_you", "submitted", "confirmed", "replied",
          "interview", "offer")
SENT = ("submitted", "confirmed", "replied", "interview", "offer", "accepted", "rejected")
ALIASES = {"applied": "submitted", "sent": "submitted", "verified": "confirmed", "rejection": "rejected",
           "declined": "rejected", "screen": "interview", "phone_screen": "interview", "assessment": "interview",
           "expired": "closed", "needs you": "needs_you", "needs-you": "needs_you", "hired": "accepted"}
PROOF_KINDS = ("email", "page", "confirm_email", "confirm_page", "screenshot", "portal", "letter")

# Fields an upsert from search or scoring may fill or refresh. Everything else (status, proof, documents,
# follow-up, notes) changes only through update().
IDENTITY = ("company", "title", "url", "apply_route", "ats", "source", "lane", "location", "mode", "country",
            "posted_at", "currency", "pay_unit")
REFRESH = ("closes_at", "pay_min", "pay_max", "fit_score", "fit_reasons", "tier", "family")
DATE_COLUMNS = ("posted_at", "closes_at", "submitted_at", "follow_up_at", "reply_at")
NUMBER_COLUMNS = ("pay_min", "pay_max", "fit_score", "ats_score")


class TrackerError(ValueError):
    pass


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def normalize_status(s: str) -> str:
    v = (s or "").strip().lower()
    v = ALIASES.get(v, v).replace(" ", "_")
    if v not in STATUSES:
        raise TrackerError(f"unknown status {s!r}; use one of {', '.join(STATUSES)}")
    return v


def _s(v) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    if isinstance(v, (list, tuple)):
        return "; ".join(str(x) for x in v)
    return str(v)


def row_from_job(job: dict) -> dict:
    """A search or scoring result (callback.sources job dict) as a tracker row."""
    r = {c: "" for c in COLUMNS}
    r.update({"company": job.get("company", ""), "title": job.get("title", ""), "url": job.get("url", ""),
              "apply_route": job.get("apply_url") or job.get("url", ""), "ats": job.get("ats", ""), "source": job.get("source", ""),
              "lane": job.get("lane") or "", "location": job.get("location", ""),
              "mode": job.get("mode") or ("remote" if job.get("remote") else ""), "country": job.get("country") or "",
              "posted_at": job.get("posted_at") or "", "closes_at": job.get("closes_at") or "",
              "pay_min": job.get("pay_min") or "", "pay_max": job.get("pay_max") or "", "currency": job.get("currency") or "",
              "pay_unit": job.get("pay_unit") or "",
              "fit_score": job.get("fit_score", ""), "fit_reasons": "; ".join(job.get("fit_reasons") or []),
              "tier": job.get("tier", ""), "family": job.get("family") or "", "status": "found", "verified": "no",
              "notes": job.get("pay") or ""})
    r = {k: _s(v) for k, v in r.items()}
    r["dedupe_key"] = job.get("dedupe_key") or dkey(r["company"], r["title"])
    return r


def _proof_ok(row: dict) -> bool:
    return bool((row.get("evidence_ref") or "").strip()) and (row.get("evidence_kind") or "") in PROOF_KINDS


def _guess_kind(ref: str) -> str:
    low = (ref or "").lower()
    if low.startswith("email") or "@" in low or "subject" in low:
        return "email"
    if low.startswith("screenshot") or low.endswith((".png", ".jpg", ".jpeg", ".pdf")):
        return "screenshot"
    return "page"


def _parse_day(s: str) -> date | None:
    try:
        return datetime.fromisoformat(str(s).replace("Z", "+00:00")[:19]).date()
    except ValueError:
        try:
            return datetime.strptime(str(s)[:10], "%Y-%m-%d").date()
        except ValueError:
            return None


def company_recent(rows: list[dict], company: str, today: date | None = None, days: int = 30) -> list[dict]:
    """Rows sent to this employer in the last `days` (RULES: at most 2 per employer in 30 days)."""
    today = today or date.today()
    ck = norm_company(company)
    out = []
    for r in rows:
        if norm_company(r.get("company", "")) != ck or r.get("status") not in SENT:
            continue
        d = _parse_day(r.get("submitted_at", ""))
        if d and (today - d).days <= days:
            out.append(r)
    return out


class Tracker:
    """Shared logic. Subclasses implement _load_rows, _save_rows, _load_events, _append_events."""

    note = ""  # set when a requested backend fell back to another

    # --- storage hooks
    def _load_rows(self) -> list[dict]:
        raise NotImplementedError

    def _save_rows(self, rows: list[dict]) -> None:
        raise NotImplementedError

    def _load_events(self) -> list[dict]:
        raise NotImplementedError

    def _append_events(self, events: list[dict]) -> None:
        raise NotImplementedError

    # --- reading
    def rows(self) -> list[dict]:
        return [{c: _s(r.get(c, "")) for c in COLUMNS} for r in self._load_rows()]

    def events(self) -> list[dict]:
        return self._load_events()

    def get(self, rid: str) -> dict | None:
        return next((r for r in self.rows() if r.get("id") == str(rid)), None)

    def find(self, dedupe_key: str) -> dict | None:
        return next((r for r in self.rows() if r.get("dedupe_key") == dedupe_key), None)

    # --- writing
    def event(self, rid: str, kind: str, detail: str = "") -> None:
        self._append_events([{"application_id": str(rid), "at": now(), "kind": kind, "detail": detail[:500]}])

    @staticmethod
    def next_id(rows: list[dict]) -> str:
        return str(max([int(r["id"]) for r in rows if str(r.get("id", "")).isdigit()] + [0]) + 1)

    def add(self, jobs: list[dict]) -> list[dict]:
        """Insert roles not tracked yet. Returns only the new rows (repeats are skipped)."""
        return self.upsert(jobs)["inserted"]

    def upsert(self, items: list[dict], protect: bool = True) -> dict:
        """Idempotent insert-or-update by dedupe_key.

        items are job dicts (from search) or tracker rows. With protect=True (the default, used by search and
        scoring) an existing row only gets empty identity fields filled and scoring fields refreshed. With
        protect=False (imports from another backend) every non-empty field is applied through the same checks
        as update(). Running the same items twice changes nothing the second time.
        """
        rows = self.rows()
        index = {r["dedupe_key"]: r for r in rows if r.get("dedupe_key")}
        res: dict[str, list] = {"inserted": [], "updated": [], "unchanged": []}
        events = []
        for item in items:
            is_row = "dedupe_key" in item and ("status" in item or "verified" in item) and "apply_url" not in item
            new = {c: _s(item.get(c, "")) for c in COLUMNS} if is_row else row_from_job(item)
            if not new.get("dedupe_key"):
                new["dedupe_key"] = dkey(new.get("company", ""), new.get("title", ""))
            if not new["dedupe_key"].strip("|"):
                raise TrackerError("a row needs a company and a title (or a dedupe_key)")
            cur = index.get(new["dedupe_key"])
            if cur is None:
                new["id"] = new.get("id") if (new.get("id") and new["id"] not in {r["id"] for r in rows}) else self.next_id(rows)
                new["status"] = normalize_status(new.get("status") or "found")
                if new.get("verified") == "yes" and not _proof_ok(new):
                    new["verified"] = "no"
                if new["status"] == "confirmed" and not _proof_ok(new):
                    new["status"] = "submitted"
                new["verified"] = new.get("verified") or "no"
                rows.append(new)
                index[new["dedupe_key"]] = new
                res["inserted"].append(new)
                events.append({"application_id": new["id"], "at": now(), "kind": "found",
                               "detail": f"{new['company']} | {new['title']}"})
                continue
            changes = {}
            if protect:
                if cur.get("status") == OUTSIDE and new.get("source") != "manual":  # the same role, found again inside the area
                    events.append({"application_id": cur["id"], "at": now(), "kind": "area", "detail":
                                   f"open again: found in {new.get('location')}; before, {cur.get('location')}, {cur.get('url')}"[:500]})
                    cur.update({c: new.get(c, "") for c in (*IDENTITY, *REFRESH, "notes")}, status="found")
                    res["updated"].append(cur)
                    continue
                for c in IDENTITY:
                    if new.get(c) and not cur.get(c):
                        changes[c] = new[c]
                for c in REFRESH:
                    if new.get(c) and new[c] != cur.get(c):
                        changes[c] = new[c]
            else:
                changes = {c: v for c, v in new.items() if c not in ("id", "dedupe_key") and v and v != cur.get(c)}
                if "status" in changes:
                    changes["status"] = normalize_status(changes["status"])
                self._check_proof(cur, changes)
            if changes:
                cur.update(changes)
                res["updated"].append(cur)
                events.append({"application_id": cur["id"], "at": now(), "kind": "update",  # "search:" tells it from an edit (area.py)
                               "detail": (("search: " if protect else "") + json.dumps(changes, ensure_ascii=False))[:500]})
            else:
                res["unchanged"].append(cur)
        if res["inserted"] or res["updated"]:
            self._save_rows(rows)
            self._append_events(events)
        return res

    @staticmethod
    def _check_proof(cur: dict, changes: dict) -> None:
        merged = {**cur, **changes}
        if (changes.get("evidence_ref") and not changes.get("evidence_kind")
                and merged.get("evidence_kind") not in PROOF_KINDS):
            changes["evidence_kind"] = _guess_kind(changes["evidence_ref"])
            merged["evidence_kind"] = changes["evidence_kind"]
        wants_verified = changes.get("verified") == "yes" or changes.get("status") == "confirmed"
        if wants_verified and not _proof_ok(merged):
            raise TrackerError("confirmed needs proof: pass the confirmation email subject or page as evidence_ref "
                               f"and a proof kind ({', '.join(PROOF_KINDS)})")
        if changes.get("status") == "confirmed":
            changes["verified"] = "yes"

    def update(self, rid: str, **changes) -> dict:
        unknown = [k for k in changes if k not in COLUMNS]
        if unknown:
            raise TrackerError(f"unknown field(s): {', '.join(unknown)}")
        if "id" in changes or "dedupe_key" in changes:
            raise TrackerError("id and dedupe_key cannot be changed")
        changes = {k: _s(v) for k, v in changes.items()}
        rows = self.rows()
        cur = next((r for r in rows if r.get("id") == str(rid)), None)
        if cur is None:
            raise KeyError(f"no tracker row with id {rid}")
        if cur.get("status") == OUTSIDE:
            changes.setdefault("status", "found")  # somebody works on it: it is open again, wherever it is
        if "status" in changes:
            changes["status"] = normalize_status(changes["status"])
            if changes["status"] == "submitted" and not (changes.get("submitted_at") or cur.get("submitted_at")):
                changes["submitted_at"] = datetime.now().date().isoformat()  # the person's own day, not world time
        self._check_proof(cur, changes)
        before = cur.get("status")
        cur.update(changes)
        self._save_rows(rows)
        kind = changes["status"] if changes.get("status") and changes["status"] != before else (
            "verified" if changes.get("verified") == "yes" else "update")
        self.event(cur["id"], kind, json.dumps(changes, ensure_ascii=False)[:500])
        return cur

    def set_area(self, change: dict[str, tuple[str, str]]) -> None:
        """Set picks aside or bring them back: {id: (status, why)}. Nothing else in the row changes (area.py)."""
        rows = self.rows()
        for r in rows:
            if r["id"] in change:
                r["status"] = change[r["id"]][0]
        self._save_rows(rows)
        self._append_events([{"application_id": i, "at": now(), "kind": "area", "detail": why[:500]} for i, (_, why) in change.items()])

    def mark_verified(self, rid: str, evidence_ref: str, evidence_kind: str = "email") -> dict:
        return self.update(rid, status="confirmed", evidence_ref=evidence_ref, evidence_kind=evidence_kind)

    def import_rows(self, rows: list[dict]) -> dict:
        """Merge rows from another backend or an artifact export (same checks as update)."""
        return self.upsert([{**r, "status": r.get("status") or "found", "verified": r.get("verified") or "no"} for r in rows],
                           protect=False)


# ------------------------------------------------------------------ CSV

class CsvTracker(Tracker):
    def __init__(self, path: Path | None = None):
        self.path = Path(path) if path else paths.me("tracker.csv")
        self.events_path = self.path.with_name("tracker-events.csv")

    def _load_rows(self) -> list[dict]:
        if not self.path.is_file():
            return []
        with self.path.open(newline="", encoding="utf-8") as f:
            return [dict(r) for r in csv.DictReader(f)]

    def _save_rows(self, rows: list[dict]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        with tmp.open("w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=COLUMNS, extrasaction="ignore")
            w.writeheader()
            for r in rows:
                w.writerow({c: r.get(c, "") for c in COLUMNS})
        tmp.replace(self.path)

    _write = _save_rows  # older name

    def _event_header(self) -> list[str] | None:
        if not self.events_path.is_file() or self.events_path.stat().st_size == 0:
            return None
        with self.events_path.open(newline="", encoding="utf-8") as f:
            return next(csv.reader(f), None)

    def _append_events(self, events: list[dict]) -> None:
        self.events_path.parent.mkdir(parents=True, exist_ok=True)
        header = self._event_header()
        legacy = header == LEGACY_EVENT_COLUMNS
        with self.events_path.open("a", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            if header is None:
                w.writerow(EVENT_COLUMNS)
            for e in events:
                w.writerow([e["at"], e["application_id"], e["kind"], e["detail"]] if legacy else
                           [e["application_id"], e["at"], e["kind"], e["detail"]])

    def _load_events(self) -> list[dict]:
        if not self.events_path.is_file():
            return []
        with self.events_path.open(newline="", encoding="utf-8") as f:
            out = []
            for r in csv.DictReader(f):
                if "application_id" not in r:  # older files: at,id,event,detail
                    r = {"application_id": r.get("id", ""), "at": r.get("at", ""), "kind": r.get("event", ""),
                         "detail": r.get("detail", "")}
                out.append({k: r.get(k) or "" for k in EVENT_COLUMNS})
            return out


# ------------------------------------------------------------------ SQLite

class SqliteTracker(Tracker):
    """Two tables, applications and events, with a unique key on dedupe_key."""

    def __init__(self, path: Path | None = None):
        self.db = Path(path) if path else paths.me("tracker.sqlite")
        self.path = self.db
        self.db.parent.mkdir(parents=True, exist_ok=True)
        with self._conn() as c:
            c.execute(f"CREATE TABLE IF NOT EXISTS applications ({', '.join(col + ' TEXT' for col in COLUMNS)}, "
                      "UNIQUE(dedupe_key))")
            c.execute("CREATE TABLE IF NOT EXISTS events (application_id TEXT, at TEXT, kind TEXT, detail TEXT)")
            c.execute("CREATE INDEX IF NOT EXISTS events_app ON events(application_id)")
            legacy = c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='apps'").fetchone()
            if legacy and not c.execute("SELECT COUNT(*) FROM applications").fetchone()[0]:
                cols = [r[1] for r in c.execute("PRAGMA table_info(apps)")]
                shared = [col for col in COLUMNS if col in cols]
                c.execute(f"INSERT OR IGNORE INTO applications ({', '.join(shared)}) SELECT {', '.join(shared)} FROM apps")

    def _conn(self) -> sqlite3.Connection:
        return sqlite3.connect(self.db)

    def _load_rows(self) -> list[dict]:
        with self._conn() as c:
            c.row_factory = sqlite3.Row
            return [dict(r) for r in c.execute("SELECT * FROM applications ORDER BY CAST(id AS INTEGER)")]

    def _save_rows(self, rows: list[dict]) -> None:
        with self._conn() as c:  # one transaction
            c.execute("DELETE FROM applications")
            c.executemany(f"INSERT INTO applications ({', '.join(COLUMNS)}) VALUES ({', '.join('?' for _ in COLUMNS)})",
                          [[_s(r.get(col, "")) for col in COLUMNS] for r in rows])

    def _load_events(self) -> list[dict]:
        with self._conn() as c:
            c.row_factory = sqlite3.Row
            return [dict(r) for r in c.execute("SELECT application_id, at, kind, detail FROM events ORDER BY rowid")]

    def _append_events(self, events: list[dict]) -> None:
        with self._conn() as c:
            c.executemany("INSERT INTO events VALUES (?, ?, ?, ?)",
                          [[e["application_id"], e["at"], e["kind"], e["detail"]] for e in events])


# ------------------------------------------------------------------ Excel

def _col_letter(i: int) -> str:
    s = ""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        s = chr(65 + r) + s
    return s


def _xlsx_sheet_xml(header: list[str], rows: list[list[str]], status_col: int | None) -> str:
    out = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
           '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">',
           '<sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/>'
           '</sheetView></sheetViews><sheetData>']
    for ri, vals in enumerate([header] + rows, start=1):
        style = ' s="1"' if ri == 1 else ""
        cells = "".join(f'<c r="{_col_letter(ci)}{ri}" t="inlineStr"{style}><is><t xml:space="preserve">'
                        f'{xml_escape(_s(v))}</t></is></c>' for ci, v in enumerate(vals))
        out.append(f'<row r="{ri}">{cells}</row>')
    out.append("</sheetData>")
    if status_col is not None:
        L = _col_letter(status_col)
        out.append(f'<dataValidations count="1"><dataValidation type="list" allowBlank="1" sqref="{L}2:{L}5000">'
                   f'<formula1>"{",".join(STATUSES)}"</formula1></dataValidation></dataValidations>')
    out.append("</worksheet>")
    return "".join(out)


def write_xlsx_stdlib(path: Path, sheets: dict[str, tuple[list[str], list[list[str]]]]) -> Path:
    """A plain .xlsx (inline strings, bold frozen header, status dropdown) with no third-party packages."""
    names = list(sheets)
    ct = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
          '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
          '<Default Extension="xml" ContentType="application/xml"/>'
          '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
          '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
          + "".join(f'<Override PartName="/xl/worksheets/sheet{i + 1}.xml" '
                    'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>' for i in range(len(names)))
          + "</Types>")
    rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
            '</Relationships>')
    wb = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
          'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>'
          + "".join(f'<sheet name="{xml_escape(n)}" sheetId="{i + 1}" r:id="rId{i + 1}"/>' for i, n in enumerate(names))
          + "</sheets></workbook>")
    wb_rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
               + "".join(f'<Relationship Id="rId{i + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
                         f'Target="worksheets/sheet{i + 1}.xml"/>' for i in range(len(names)))
               + f'<Relationship Id="rId{len(names) + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" '
                 'Target="styles.xml"/></Relationships>')
    styles = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
              '<fonts count="2"><font><sz val="11"/><name val="Calibri"/></font><font><b/><sz val="11"/><name val="Calibri"/></font></fonts>'
              '<fills count="2"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill></fills>'
              '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
              '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
              '<cellXfs count="2"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
              '<xf numFmtId="0" fontId="1" fillId="0" borderId="0" xfId="0" applyFont="1"/></cellXfs></styleSheet>')
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", ct)
        z.writestr("_rels/.rels", rels)
        z.writestr("xl/workbook.xml", wb)
        z.writestr("xl/_rels/workbook.xml.rels", wb_rels)
        z.writestr("xl/styles.xml", styles)
        for i, n in enumerate(names):
            header, data = sheets[n]
            z.writestr(f"xl/worksheets/sheet{i + 1}.xml",
                       _xlsx_sheet_xml(header, data, header.index("status") if "status" in header else None))
    tmp.replace(path)
    return path


def read_xlsx_stdlib(path: Path) -> dict[str, list[dict]]:
    """Read every sheet of a simple .xlsx into dicts keyed by the header row (shared or inline strings, numbers)."""
    import xml.etree.ElementTree as ET
    ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
          "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships"}
    out: dict[str, list[dict]] = {}
    with zipfile.ZipFile(path) as z:
        shared = []
        if "xl/sharedStrings.xml" in z.namelist():
            for si in ET.fromstring(z.read("xl/sharedStrings.xml")).findall("m:si", ns):
                shared.append("".join(t.text or "" for t in si.iter(f"{{{ns['m']}}}t")))
        wb = ET.fromstring(z.read("xl/workbook.xml"))
        rels = ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
        target = {r.get("Id"): r.get("Target") for r in rels}
        for sh in wb.find("m:sheets", ns):
            t = target[sh.get(f"{{{ns['r']}}}id")].lstrip("/")
            t = t if t.startswith("xl/") else "xl/" + t
            grid = []
            for row in ET.fromstring(z.read(t)).iter(f"{{{ns['m']}}}row"):
                vals: dict[int, str] = {}
                for c in row.findall("m:c", ns):
                    ref = re.match(r"[A-Z]+", c.get("r", "A")).group(0)
                    ci = 0
                    for ch in ref:
                        ci = ci * 26 + ord(ch) - 64
                    typ = c.get("t")
                    if typ == "inlineStr":
                        v = "".join(x.text or "" for x in c.iter(f"{{{ns['m']}}}t"))
                    else:
                        node = c.find("m:v", ns)
                        v = node.text if node is not None and node.text else ""
                        if typ == "s" and v:
                            v = shared[int(v)]
                        elif typ is None and v:
                            v = _s(float(v)) if re.fullmatch(r"-?\d+(\.\d+)?", v) else v
                    vals[ci - 1] = v
                grid.append([vals.get(i, "") for i in range(max(vals) + 1)] if vals else [])
            if grid:
                head = grid[0]
                out[sh.get("name")] = [dict(zip(head, r + [""] * (len(head) - len(r)))) for r in grid[1:] if any(r)]
            else:
                out[sh.get("name")] = []
    return out


def openpyxl_available() -> bool:
    try:
        import openpyxl  # noqa: F401
        return True
    except ImportError:
        return False


class ExcelTracker(Tracker):
    """me/tracker.xlsx with tabs `applications` and `events`. Formatting added by hand in Excel is not kept
    when Callback rewrites the file; keep notes in the notes column."""

    def __init__(self, path: Path | None = None, use_openpyxl: bool | None = None):
        self.path = Path(path) if path else paths.me("tracker.xlsx")
        self.use_openpyxl = openpyxl_available() if use_openpyxl is None else use_openpyxl

    def _read(self) -> dict[str, list[dict]]:
        if not self.path.is_file():
            return {"applications": [], "events": []}
        if self.use_openpyxl:
            import openpyxl
            wb = openpyxl.load_workbook(self.path, read_only=True, data_only=True)
            out = {}
            for ws in wb.worksheets:
                it = ws.iter_rows(values_only=True)
                head = [_s(h) for h in (next(it, None) or [])]
                out[ws.title] = [dict(zip(head, [_s(v) for v in r])) for r in it if any(v not in (None, "") for v in r)]
            wb.close()
            return out
        return read_xlsx_stdlib(self.path)

    def _write_all(self, rows: list[dict], events: list[dict]) -> None:
        apps = (COLUMNS, [[_s(r.get(c, "")) for c in COLUMNS] for r in rows])
        evs = (EVENT_COLUMNS, [[_s(e.get(c, "")) for c in EVENT_COLUMNS] for e in events])
        if not self.use_openpyxl:
            write_xlsx_stdlib(self.path, {"applications": apps, "events": evs})
            return
        import openpyxl
        from openpyxl.styles import Font
        from openpyxl.worksheet.datavalidation import DataValidation
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "applications"
        for name, (head, data) in (("applications", apps), ("events", evs)):
            sheet = ws if name == "applications" else wb.create_sheet("events")
            sheet.append(list(head))
            for r in data:
                sheet.append(r)
            for cell in sheet[1]:
                cell.font = Font(bold=True)
            sheet.freeze_panes = "A2"
        L = _col_letter(COLUMNS.index("status"))
        dv = DataValidation(type="list", formula1='"' + ",".join(STATUSES) + '"', allow_blank=True)
        ws.add_data_validation(dv)
        dv.add(f"{L}2:{L}5000")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp.xlsx")
        wb.save(tmp)
        tmp.replace(self.path)

    def _load_rows(self) -> list[dict]:
        return self._read().get("applications", [])

    def _load_events(self) -> list[dict]:
        return [{k: _s(e.get(k, "")) for k in EVENT_COLUMNS} for e in self._read().get("events", [])]

    def _save_rows(self, rows: list[dict]) -> None:
        self._write_all(rows, self._load_events())

    def _append_events(self, events: list[dict]) -> None:
        data = self._read()
        self._write_all(data.get("applications", []), [{k: _s(e.get(k, "")) for k in EVENT_COLUMNS}
                                                       for e in data.get("events", [])] + events)


# ------------------------------------------------------------------ exports

def export_csv(rows: list[dict], path: Path) -> Path:
    with Path(path).open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow(r)
    return Path(path)


def export_json(rows: list[dict], events: list[dict] | None = None, path: Path | None = None) -> dict:
    """The tracker as one JSON document, for a chat artifact (table view) or a state pack. Round-trips through
    import_json."""
    doc = {"schema": "callback-tracker", "version": 1, "generated_at": now(), "columns": COLUMNS,
           "event_columns": EVENT_COLUMNS, "statuses": list(STATUSES),
           "applications": [{c: _s(r.get(c, "")) for c in COLUMNS} for r in rows],
           "events": [{c: _s(e.get(c, "")) for c in EVENT_COLUMNS} for e in (events or [])]}
    if path:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_text(json.dumps(doc, indent=1, ensure_ascii=False), encoding="utf-8")
    return doc


def import_json(src: Path | str | dict) -> tuple[list[dict], list[dict]]:
    if isinstance(src, dict):
        doc = src
    elif isinstance(src, Path) or (isinstance(src, str) and not src.lstrip().startswith(("{", "["))):
        doc = json.loads(Path(src).read_text(encoding="utf-8"))
    else:
        doc = json.loads(src)
    if isinstance(doc, list):  # a bare list of rows
        return doc, []
    if doc.get("schema") not in (None, "callback-tracker"):
        raise TrackerError("not a Callback tracker export")
    return list(doc.get("applications") or []), list(doc.get("events") or [])


# ------------------------------------------------------------------ remote sync (mirror the local rows)

def _row_hash(r: dict) -> str:
    return hashlib.sha1(json.dumps([_s(r.get(c, "")) for c in COLUMNS]).encode()).hexdigest()[:16]


def _event_key(e: dict) -> str:
    return hashlib.sha1(f"{e.get('application_id')}|{e.get('at')}|{e.get('kind')}|{e.get('detail')}".encode()).hexdigest()[:16]


def _token(env_name: str, what: str) -> str:
    tok = os.environ.get(env_name, "")
    if not tok:
        raise TrackerError(f"{what} sync needs a token in the environment variable {env_name}. "
                           f"Save it with your secret store and export it; Callback never stores or prints it.")
    return tok


class GoogleSheetsSync:
    """Mirror rows to a Google Sheet (tabs applications + events) with gspread. Idempotent by dedupe_key:
    changed rows are rewritten in place, new rows appended, unchanged rows left alone."""

    def __init__(self, sheet: str, credentials_file: str | None = None, client: Any = None):
        self.sheet = sheet
        self.credentials_file = credentials_file
        self.client = client

    def _open(self):
        if self.client is None:
            try:
                import gspread
            except ImportError:
                raise TrackerError("Google Sheets sync needs gspread: pip install gspread. "
                                   "Or export a CSV and import it in Sheets (File, Import).") from None
            self.client = (gspread.service_account(filename=self.credentials_file) if self.credentials_file
                           else gspread.oauth())
        if self.sheet.startswith("http"):
            return self.client.open_by_url(self.sheet)
        return self.client.open_by_key(self.sheet)

    @staticmethod
    def _tab(ss, name: str, cols: int):
        try:
            return ss.worksheet(name)
        except Exception:  # gspread.WorksheetNotFound, without importing gspread
            return ss.add_worksheet(title=name, rows=1000, cols=cols)

    def _status_dropdown(self, ss, ws) -> None:
        ci = COLUMNS.index("status")
        body = {"requests": [{"setDataValidation": {
            "range": {"sheetId": ws.id, "startRowIndex": 1, "startColumnIndex": ci, "endColumnIndex": ci + 1},
            "rule": {"condition": {"type": "ONE_OF_LIST", "values": [{"userEnteredValue": s} for s in STATUSES]},
                     "showCustomUi": True, "strict": False}}}]}
        try:
            ss.batch_update(body)
        except Exception:
            pass  # the dropdown is a nicety; rows still sync

    def push(self, rows: list[dict], events: list[dict] | None = None) -> dict:
        ss = self._open()
        ws = self._tab(ss, "applications", len(COLUMNS))
        grid = ws.get_all_values()
        stats = {"inserted": 0, "updated": 0, "unchanged": 0, "events": 0}
        if not grid or grid[0][: len(COLUMNS)] != COLUMNS:
            if grid and any(any(c for c in r) for r in grid[1:]):
                raise TrackerError("the applications tab has other columns; use an empty sheet or the Callback header")
            ws.batch_update([{"range": f"A1:{_col_letter(len(COLUMNS) - 1)}1", "values": [COLUMNS]}])
            grid = [COLUMNS]
            try:
                ws.freeze(rows=1)
            except Exception:
                pass
            self._status_dropdown(ss, ws)
        ki = COLUMNS.index("dedupe_key")
        where = {r[ki]: (i + 1, r) for i, r in enumerate(grid) if i and len(r) > ki and r[ki]}
        updates, appends = [], []
        last = _col_letter(len(COLUMNS) - 1)
        for r in rows:
            vals = [_s(r.get(c, "")) for c in COLUMNS]
            hit = where.get(r.get("dedupe_key"))
            if not hit:
                appends.append(vals)
                stats["inserted"] += 1
            elif (hit[1] + [""] * len(COLUMNS))[: len(COLUMNS)] != vals:
                updates.append({"range": f"A{hit[0]}:{last}{hit[0]}", "values": [vals]})
                stats["updated"] += 1
            else:
                stats["unchanged"] += 1
        if updates:
            ws.batch_update(updates)
        if appends:
            ws.append_rows(appends, value_input_option="RAW")
        if events:
            ev = self._tab(ss, "events", len(EVENT_COLUMNS) + 1)
            eg = ev.get_all_values()
            if not eg:
                ev.append_rows([EVENT_COLUMNS + ["event_key"]], value_input_option="RAW")
                eg = [EVENT_COLUMNS]
            have = {r[4] for r in eg[1:] if len(r) > 4}
            new = [[_s(e.get(c, "")) for c in EVENT_COLUMNS] + [_event_key(e)] for e in events if _event_key(e) not in have]
            if new:
                ev.append_rows(new, value_input_option="RAW")
            stats["events"] = len(new)
        return stats


class NotionSync:
    """Mirror rows to a Notion database (REST API, stdlib). Each column is a property of the same name; `title`
    is the page title, status a select, numbers and dates typed. A `sync_hash` property skips unchanged rows.
    Events go to an optional second database with an `application` relation."""

    API = "https://api.notion.com/v1"
    VERSION = "2022-06-28"

    def __init__(self, database_id: str, token_env: str = "NOTION_TOKEN", events_database_id: str = "",
                 http: Any = None):
        from .http import Http
        self.database_id = database_id
        self.events_database_id = events_database_id
        self.token_env = token_env
        self.http = http or Http(min_interval=0.35, max_requests=5000, per_host_cap=5000)  # Notion: about 3 a second

    def _h(self) -> dict:
        return {"Authorization": f"Bearer {_token(self.token_env, 'Notion')}", "Notion-Version": self.VERSION,
                "Content-Type": "application/json", "Accept": "application/json"}

    def _call(self, method: str, path: str, body: dict | None = None) -> dict:
        import urllib.error
        try:
            return self.http.request(method, self.API + path, data=body, headers=self._h(), check_bot=False,
                                     use_cache=False).json()
        except urllib.error.HTTPError as e:
            raise TrackerError(f"Notion said HTTP {e.code} on {path.split('/')[1]}; check the database id and that the "
                               "integration is shared with it") from None

    @staticmethod
    def schema() -> dict:
        """Database properties, for creating the database (POST /v1/databases) or checking one."""
        props: dict[str, dict] = {}
        for c in COLUMNS + ["sync_hash"]:
            if c == "title":
                props[c] = {"title": {}}
            elif c == "status":
                props[c] = {"select": {"options": [{"name": s} for s in STATUSES]}}
            elif c in NUMBER_COLUMNS:
                props[c] = {"number": {}}
            elif c in DATE_COLUMNS:
                props[c] = {"date": {}}
            elif c in ("url", "apply_route"):
                props[c] = {"url": {}}
            elif c == "verified":
                props[c] = {"checkbox": {}}
            else:
                props[c] = {"rich_text": {}}
        return props

    @staticmethod
    def properties(r: dict) -> dict:
        out: dict[str, dict] = {}
        for c, spec in NotionSync.schema().items():
            v = _row_hash(r) if c == "sync_hash" else _s(r.get(c, ""))
            kind = next(iter(spec))
            if kind == "title":
                out[c] = {"title": [{"text": {"content": v[:2000]}}]}
            elif kind == "select":
                out[c] = {"select": {"name": v} if v else None}
            elif kind == "number":
                try:
                    out[c] = {"number": float(v) if v else None}
                except ValueError:
                    out[c] = {"number": None}
            elif kind == "date":
                d = _parse_day(v) if v else None
                out[c] = {"date": {"start": d.isoformat()} if d else None}
            elif kind == "url":
                out[c] = {"url": v or None}
            elif kind == "checkbox":
                out[c] = {"checkbox": v == "yes"}
            else:
                out[c] = {"rich_text": [{"text": {"content": v[:2000]}}] if v else []}
        return out

    @staticmethod
    def _plain(prop: dict) -> str:
        for k in ("rich_text", "title"):
            if k in prop:
                return "".join(x.get("plain_text") or x.get("text", {}).get("content", "") for x in prop[k] or [])
        return ""

    def _query_all(self, db: str, key_prop: str) -> dict[str, tuple[str, str]]:
        found, cursor = {}, None
        while True:
            body = {"page_size": 100, **({"start_cursor": cursor} if cursor else {})}
            res = self._call("POST", f"/databases/{db}/query", body)
            for p in res.get("results", []):
                pr = p.get("properties", {})
                k = self._plain(pr.get(key_prop, {}))
                if k:
                    found[k] = (p["id"], self._plain(pr.get("sync_hash", {})))
            if not res.get("has_more"):
                return found
            cursor = res.get("next_cursor")

    def push(self, rows: list[dict], events: list[dict] | None = None) -> dict:
        stats = {"inserted": 0, "updated": 0, "unchanged": 0, "events": 0}
        have = self._query_all(self.database_id, "dedupe_key")
        page_of: dict[str, str] = {}
        for r in rows:
            props = self.properties(r)
            hit = have.get(r.get("dedupe_key"))
            if hit and hit[1] == _row_hash(r):
                stats["unchanged"] += 1
                page_of[r.get("id", "")] = hit[0]
            elif hit:
                self._call("PATCH", f"/pages/{hit[0]}", {"properties": props})
                stats["updated"] += 1
                page_of[r.get("id", "")] = hit[0]
            else:
                res = self._call("POST", "/pages", {"parent": {"database_id": self.database_id}, "properties": props})
                stats["inserted"] += 1
                page_of[r.get("id", "")] = res.get("id", "")
        if events and self.events_database_id:
            seen = self._query_all(self.events_database_id, "event_key")
            for e in events:
                k = _event_key(e)
                if k in seen:
                    continue
                props = {"kind": {"title": [{"text": {"content": _s(e.get("kind"))}}]},
                         "event_key": {"rich_text": [{"text": {"content": k}}]},
                         "application_id": {"rich_text": [{"text": {"content": _s(e.get("application_id"))}}]},
                         "detail": {"rich_text": [{"text": {"content": _s(e.get("detail"))[:2000]}}]}}
                d = _parse_day(e.get("at", ""))
                if d:
                    props["at"] = {"date": {"start": _s(e.get("at"))}}
                pid = page_of.get(_s(e.get("application_id")))
                if pid:
                    props["application"] = {"relation": [{"id": pid}]}
                self._call("POST", "/pages", {"parent": {"database_id": self.events_database_id}, "properties": props})
                stats["events"] += 1
        return stats


class AirtableSync:
    """Mirror rows to an Airtable table with the API's upsert (merge on dedupe_key), 10 records a request.
    Field names equal the column names; typecast lets Airtable fill select and number fields from text."""

    API = "https://api.airtable.com/v0"

    def __init__(self, base_id: str, table: str = "applications", events_table: str = "",
                 token_env: str = "AIRTABLE_TOKEN", http: Any = None):
        from .http import Http
        self.base_id, self.table, self.events_table, self.token_env = base_id, table, events_table, token_env
        self.http = http or Http(min_interval=0.25, max_requests=5000, per_host_cap=5000)  # Airtable: 5 a second

    def _upsert(self, table: str, merge_on: str, records: list[dict]) -> dict:
        import urllib.error
        from urllib.parse import quote
        h = {"Authorization": f"Bearer {_token(self.token_env, 'Airtable')}", "Content-Type": "application/json",
             "Accept": "application/json"}
        stats = {"inserted": 0, "updated": 0}
        for i in range(0, len(records), 10):
            body = {"performUpsert": {"fieldsToMergeOn": [merge_on]}, "typecast": True,
                    "records": [{"fields": f} for f in records[i:i + 10]]}
            try:
                res = self.http.request("PATCH", f"{self.API}/{self.base_id}/{quote(table)}", data=body, headers=h, use_cache=False,
                                        check_bot=False).json()
            except urllib.error.HTTPError as e:
                raise TrackerError(f"Airtable said HTTP {e.code}; check the base id, table name and token scopes") from None
            stats["inserted"] += len(res.get("createdRecords") or [])
            stats["updated"] += len(res.get("updatedRecords") or [])
        return stats

    def push(self, rows: list[dict], events: list[dict] | None = None) -> dict:
        recs = [{c: _s(r.get(c, "")) for c in COLUMNS} for r in rows]
        st = self._upsert(self.table, "dedupe_key", recs) if recs else {"inserted": 0, "updated": 0}
        st["events"] = 0
        if events and self.events_table:
            ev = [{**{c: _s(e.get(c, "")) for c in EVENT_COLUMNS}, "event_key": _event_key(e)} for e in events]
            st["events"] = self._upsert(self.events_table, "event_key", ev)["inserted"]
        return st


# ------------------------------------------------------------------ choosing a backend

def _kind(kind: str | None) -> str:
    k = (kind or "csv").lower()
    for name, words in (("sqlite", ("sqlite", "database", "db")), ("excel", ("excel", "xlsx")),
                        ("sheets", ("sheet", "google")), ("notion", ("notion",)), ("airtable", ("airtable",)),
                        ("artifact", ("artifact", "json", "chat"))):
        if any(w in k for w in words):
            return name
    return "csv"


def open_tracker(kind: str | None = None, base: Path | None = None) -> Tracker:
    """kind is answers.yaml `tracker` (csv | sqlite | excel | google sheets | notion | airtable | artifact ...).
    Local kinds store the rows. Remote kinds keep the local CSV as the source of truth and mirror it with
    sync(); the artifact kind exports JSON."""
    k = _kind(kind)
    d = Path(base) if base else paths.me_dir()
    if k == "sqlite":
        return SqliteTracker(d / "tracker.sqlite")
    if k == "excel":
        return ExcelTracker(d / "tracker.xlsx")
    t = CsvTracker(d / "tracker.csv")
    if k in ("sheets", "notion", "airtable"):
        t.note = f"Rows live in tracker.csv; run the tracker sync to mirror them to {k.capitalize()}."
    elif k == "artifact":
        t.note = "Rows live in tracker.csv; export tracker.json to load into the chat artifact."
    return t


def sync_target(kind: str | None, settings: dict | None = None):
    """The remote mirror for this tracker kind, from answers.yaml `tracker_settings` (names only, no secrets):
    sheet, credentials_file | notion_database_id, notion_events_database_id, notion_token_env |
    airtable_base, airtable_table, airtable_events_table, airtable_token_env."""
    s = settings or {}
    k = _kind(kind)
    if k == "sheets":
        if not s.get("sheet"):
            raise TrackerError("set tracker_settings.sheet to the Google Sheet URL or key")
        return GoogleSheetsSync(s["sheet"], s.get("credentials_file"))
    if k == "notion":
        if not s.get("notion_database_id"):
            raise TrackerError("set tracker_settings.notion_database_id")
        return NotionSync(s["notion_database_id"], s.get("notion_token_env") or "NOTION_TOKEN",
                          s.get("notion_events_database_id") or "")
    if k == "airtable":
        if not s.get("airtable_base"):
            raise TrackerError("set tracker_settings.airtable_base")
        return AirtableSync(s["airtable_base"], s.get("airtable_table") or "applications",
                            s.get("airtable_events_table") or "", s.get("airtable_token_env") or "AIRTABLE_TOKEN")
    return None


def sync(tracker: Tracker, kind: str | None, settings: dict | None = None, out_dir: Path | None = None) -> str:
    """Mirror the local tracker to the chosen tool. Returns one plain line for the person."""
    k = _kind(kind)
    rows, events = tracker.rows(), tracker.events()
    if k == "artifact":
        p = (Path(out_dir) if out_dir else paths.me_dir()) / "tracker.json"
        export_json(rows, events, p)
        return f"Wrote {p} ({len(rows)} rows). Load it into the tracker artifact."
    target = sync_target(kind, settings)
    if target is None:
        return f"Your tracker is local ({k}); nothing to sync."
    from .http import Blocked
    try:
        st = target.push(rows, events)
    except Blocked as e:
        return f"Stopped: {e}. Not retried; try again later."
    return (f"{k.capitalize()}: {st['inserted']} added, {st['updated']} updated, {st.get('unchanged', 0)} unchanged, "
            f"{st.get('events', 0)} events.")


def follow_up_date(submitted_at: str, days: int = 7) -> str:
    d = _parse_day(submitted_at)
    return (d + timedelta(days=days)).isoformat() if d else ""
