"""Tracker backends, remote mirrors (offline fakes), dashboard and the post-apply tools."""
import json
import sqlite3
from datetime import date, timedelta

import pytest

from callback import dashboard, tools, tracker
from callback.http import Http
from callback.tracker import (COLUMNS, AirtableSync, CsvTracker, ExcelTracker, GoogleSheetsSync, NotionSync, SqliteTracker,
                              TrackerError)

JOBS = [{"company": "Harbour Health", "title": "Medical Laboratory Assistant", "url": "https://example.org/1", "source": "ats",
         "fit_score": 8, "family": "mla"},
        {"company": "Coastline Builders", "title": "Carpenter Apprentice", "url": "https://example.org/2", "source": "board",
         "fit_score": 6, "family": "trades"}]


def backends(tmp_path):
    return [CsvTracker(tmp_path / "t.csv"), SqliteTracker(tmp_path / "t.sqlite"),
            ExcelTracker(tmp_path / "t.xlsx", use_openpyxl=False)]


@pytest.mark.parametrize("i", [0, 1, 2])
def test_upsert_idempotent_and_protected(tmp_path, i):
    t = backends(tmp_path)[i]
    r1 = t.upsert(JOBS)
    assert len(r1["inserted"]) == 2
    r2 = t.upsert(JOBS)
    assert not r2["inserted"] and not r2["updated"] and len(r2["unchanged"]) == 2
    rid = t.find(r1["inserted"][0]["dedupe_key"])["id"]
    t.update(rid, status="submitted")
    # a new search result with a better score refreshes scoring, never status
    t.upsert([{**JOBS[0], "fit_score": 9, "location": "Surrey"}])
    row = t.get(rid)
    assert row["status"] == "submitted" and row["fit_score"] == "9" and row["location"] == "Surrey"
    assert row["submitted_at"]  # set when marked submitted
    assert len(t.rows()) == 2
    kinds = [e["kind"] for e in t.events()]
    assert kinds.count("found") == 2 and "submitted" in kinds and "update" in kinds
    assert set(t.events()[0]) == {"application_id", "at", "kind", "detail"}


@pytest.mark.parametrize("i", [0, 1, 2])
def test_verified_needs_evidence(tmp_path, i):
    t = backends(tmp_path)[i]
    rid = t.add(JOBS[:1])[0]["id"]
    with pytest.raises(ValueError):
        t.update(rid, status="confirmed")
    with pytest.raises(ValueError):
        t.update(rid, verified="yes")
    with pytest.raises(ValueError):
        t.update(rid, status="nonsense")
    with pytest.raises(ValueError):
        t.update(rid, password="x")
    t.update(rid, status="confirmed", evidence_ref="email 2026-12-15: Application received")
    row = t.get(rid)
    assert row["verified"] == "yes" and row["evidence_kind"] == "email"
    assert t.update(rid, status="applied")["status"] == "submitted"  # alias


def test_import_cannot_smuggle_verified(tmp_path):
    t = CsvTracker(tmp_path / "t.csv")
    row = {**tracker.row_from_job(JOBS[0]), "status": "confirmed", "verified": "yes"}
    t.import_rows([row])
    got = t.rows()[0]
    assert got["verified"] == "no" and got["status"] == "submitted"
    with pytest.raises(ValueError):
        t.import_rows([{**got, "verified": "yes"}])


def test_json_round_trip(tmp_path):
    a = CsvTracker(tmp_path / "a.csv")
    rid = a.add(JOBS)[0]["id"]
    a.update(rid, status="confirmed", evidence_ref="page: Thanks for applying", evidence_kind="page")
    doc = tracker.export_json(a.rows(), a.events(), tmp_path / "tracker.json")
    assert doc["columns"] == COLUMNS and len(doc["applications"]) == 2
    rows, events = tracker.import_json(tmp_path / "tracker.json")
    b = SqliteTracker(tmp_path / "b.sqlite")
    b.import_rows(rows)
    assert {r["dedupe_key"]: r["status"] for r in b.rows()} == {r["dedupe_key"]: r["status"] for r in a.rows()}
    assert b.import_rows(rows)["inserted"] == [] and b.import_rows(rows)["updated"] == []
    with pytest.raises(TrackerError):
        tracker.import_json({"schema": "other"})


def test_legacy_event_header_and_template_header(tmp_path):
    t = CsvTracker(tmp_path / "t.csv")
    (tmp_path / "tracker-events.csv").write_text("at,id,event,detail\n2026-01-01T00:00:00Z,9,found,x\n")
    t.add(JOBS[:1])
    ev = t.events()
    assert ev[0] == {"application_id": "9", "at": "2026-01-01T00:00:00Z", "kind": "found", "detail": "x"}
    assert ev[1]["kind"] == "found" and ev[1]["application_id"] == "1"
    t2 = CsvTracker(tmp_path / "x" / "t.csv")
    (tmp_path / "x").mkdir()
    (tmp_path / "x" / "tracker-events.csv").write_text("application_id,at,kind,detail\n")  # the template file
    t2.add(JOBS[:1])
    assert t2.events()[0]["application_id"] == "1"


def test_sqlite_unique_and_legacy_table(tmp_path):
    db = tmp_path / "old.sqlite"
    with sqlite3.connect(db) as c:
        c.execute(f"CREATE TABLE apps ({', '.join(col + ' TEXT' for col in COLUMNS)})")
        row = tracker.row_from_job(JOBS[0])
        row["id"] = "1"
        c.execute(f"INSERT INTO apps VALUES ({', '.join('?' for _ in COLUMNS)})", [row[col] for col in COLUMNS])
    t = SqliteTracker(db)
    assert len(t.rows()) == 1
    with sqlite3.connect(db) as c, pytest.raises(sqlite3.IntegrityError):
        c.execute("INSERT INTO applications (id, dedupe_key) VALUES ('2', ?)", [row["dedupe_key"]])


def test_excel_stdlib_file_reads_back(tmp_path):
    p = tmp_path / "t.xlsx"
    t = ExcelTracker(p, use_openpyxl=False)
    t.add(JOBS)
    data = tracker.read_xlsx_stdlib(p)
    assert set(data) == {"applications", "events"} and len(data["applications"]) == 2
    import zipfile
    sheet = zipfile.ZipFile(p).read("xl/worksheets/sheet1.xml").decode()
    assert "dataValidation" in sheet and "needs_you" in sheet and 'state="frozen"' in sheet


def test_excel_openpyxl(tmp_path):
    pytest.importorskip("openpyxl")
    t = ExcelTracker(tmp_path / "t.xlsx", use_openpyxl=True)
    t.add(JOBS)
    assert len(t.rows()) == 2 and t.events()


def test_open_tracker_kinds(tmp_path):
    assert isinstance(tracker.open_tracker("Google Sheets", tmp_path), CsvTracker)
    assert "Sheets" in tracker.open_tracker("google sheets", tmp_path).note
    assert isinstance(tracker.open_tracker("sqlite", tmp_path), SqliteTracker)
    assert isinstance(tracker.open_tracker("Excel", tmp_path), ExcelTracker)
    assert isinstance(tracker.open_tracker(None, tmp_path), CsvTracker)
    t = tracker.open_tracker("artifact", tmp_path)
    t.add(JOBS)
    assert "tracker.json" in tracker.sync(t, "artifact", out_dir=tmp_path)
    assert json.loads((tmp_path / "tracker.json").read_text())["schema"] == "callback-tracker"
    assert "nothing to sync" in tracker.sync(t, "csv")


def test_company_cap_helper():
    today = date(2026, 12, 16)
    rows = [{"company": "Harbour Health Inc.", "status": "submitted", "submitted_at": "2026-12-01"},
            {"company": "Harbour Health", "status": "confirmed", "submitted_at": "2026-12-10"},
            {"company": "Harbour Health", "status": "submitted", "submitted_at": "2026-10-01"},
            {"company": "Harbour Health", "status": "found", "submitted_at": ""}]
    assert len(tracker.company_recent(rows, "harbour health", today)) == 2


# ---------------------------------------------------------------- remote mirrors (fakes, no network)

class FakeWS:
    def __init__(self, title, id_=0):
        self.title, self.id, self.grid, self.frozen = title, id_, [], False

    def get_all_values(self):
        return [list(r) for r in self.grid]

    def append_rows(self, rows, value_input_option=None):
        self.grid += [list(r) for r in rows]

    def batch_update(self, updates):
        for u in updates:
            n = int(u["range"].split(":")[0][1:])
            while len(self.grid) < n:
                self.grid.append([])
            self.grid[n - 1] = list(u["values"][0])

    def freeze(self, rows=0):
        self.frozen = True


class FakeSS:
    def __init__(self):
        self.tabs, self.requests = {}, []

    def worksheet(self, name):
        if name not in self.tabs:
            raise KeyError(name)
        return self.tabs[name]

    def add_worksheet(self, title, rows, cols):
        self.tabs[title] = FakeWS(title, len(self.tabs))
        return self.tabs[title]

    def batch_update(self, body):
        self.requests.append(body)


class FakeClient:
    def __init__(self):
        self.ss = FakeSS()

    def open_by_key(self, k):
        return self.ss

    open_by_url = open_by_key


def test_sheets_sync_idempotent(tmp_path):
    t = CsvTracker(tmp_path / "t.csv")
    t.add(JOBS)
    cl = FakeClient()
    s = GoogleSheetsSync("abc", client=cl)
    assert s.push(t.rows(), t.events()) == {"inserted": 2, "updated": 0, "unchanged": 0, "events": 2}
    ws = cl.ss.tabs["applications"]
    assert ws.grid[0] == COLUMNS and ws.frozen and cl.ss.requests  # header, frozen, status dropdown
    assert s.push(t.rows(), t.events()) == {"inserted": 0, "updated": 0, "unchanged": 2, "events": 0}
    t.update("1", status="submitted")
    st = s.push(t.rows(), t.events())
    assert st["updated"] == 1 and st["inserted"] == 0 and len(ws.grid) == 3


def test_sheets_without_gspread_says_how(monkeypatch):
    import builtins
    real = builtins.__import__

    def no_gspread(name, *a, **k):
        if name == "gspread":
            raise ImportError
        return real(name, *a, **k)
    monkeypatch.setattr(builtins, "__import__", no_gspread)
    with pytest.raises(TrackerError, match="pip install gspread"):
        GoogleSheetsSync("abc").push([])


class FakeApi:
    """A tiny in-memory Notion and Airtable, behind Http's injectable opener."""

    def __init__(self, fail=None):
        self.pages, self.calls, self.fail, self.air = {}, [], fail, {}

    def __call__(self, req, timeout):
        body = json.loads(req.data.decode()) if req.data else {}
        self.calls.append((req.get_method(), req.full_url, dict(req.header_items())))
        if self.fail:
            return self.fail, {}, b"{}"
        u = req.full_url
        if "notion.com" in u:
            if u.endswith("/query"):
                db = u.split("/databases/")[1].split("/")[0]
                res = [{"id": pid, "properties": p} for pid, (d, p) in self.pages.items() if d == db]
                return 200, {"content-type": "application/json"}, json.dumps({"results": res, "has_more": False}).encode()
            if req.get_method() == "POST":
                pid = f"p{len(self.pages) + 1}"
                props = {k: ({"rich_text": [{"plain_text": v["rich_text"][0]["text"]["content"]}]} if v.get("rich_text") else v)
                         for k, v in body["properties"].items()}
                self.pages[pid] = (body["parent"]["database_id"], props)
                return 200, {"content-type": "application/json"}, json.dumps({"id": pid}).encode()
            pid = u.rsplit("/", 1)[1]
            props = {k: ({"rich_text": [{"plain_text": v["rich_text"][0]["text"]["content"]}]} if v.get("rich_text") else v)
                     for k, v in body["properties"].items()}
            self.pages[pid] = (self.pages[pid][0], props)
            return 200, {"content-type": "application/json"}, b"{}"
        table = u.rsplit("/", 1)[1]
        key = body["performUpsert"]["fieldsToMergeOn"][0]
        store = self.air.setdefault(table, {})
        created, updated = [], []
        for rec in body["records"]:
            (updated if rec["fields"][key] in store else created).append({"id": rec["fields"][key]})
            store[rec["fields"][key]] = rec["fields"]
        assert len(body["records"]) <= 10 and body["typecast"]
        return 200, {"content-type": "application/json"}, json.dumps({"createdRecords": created, "updatedRecords": updated}).encode()


def test_notion_sync(tmp_path, monkeypatch):
    monkeypatch.setenv("NOTION_TOKEN", "secret-value")
    t = CsvTracker(tmp_path / "t.csv")
    t.add(JOBS)
    api = FakeApi()
    s = NotionSync("db1", events_database_id="ev1", http=Http(min_interval=0, opener=api))
    st = s.push(t.rows(), t.events())
    assert (st["inserted"], st["events"]) == (2, 2)
    st = s.push(t.rows(), t.events())
    assert (st["inserted"], st["updated"], st["unchanged"], st["events"]) == (0, 0, 2, 0)
    t.update("2", status="ready")
    assert s.push(t.rows(), [])["updated"] == 1
    assert all(h.get("Notion-version") == NotionSync.VERSION for _, _, h in api.calls)
    props = NotionSync.properties({**t.rows()[0], "submitted_at": "2026-12-01", "verified": "yes"})
    assert props["status"]["select"]["name"] == "found" and props["verified"]["checkbox"] is True
    assert props["submitted_at"]["date"]["start"] == "2026-12-01" and props["fit_score"]["number"] == 8.0
    assert "title" in NotionSync.schema()["title"]


def test_notion_needs_token_and_429_blocks(tmp_path, monkeypatch):
    monkeypatch.delenv("NOTION_TOKEN", raising=False)
    t = CsvTracker(tmp_path / "t.csv")
    t.add(JOBS)
    with pytest.raises(TrackerError, match="NOTION_TOKEN"):
        NotionSync("db1", http=Http(min_interval=0, opener=FakeApi())).push(t.rows())
    monkeypatch.setenv("NOTION_TOKEN", "x")
    api = FakeApi(fail=429)
    http = Http(min_interval=0, opener=api)
    monkeypatch.setattr(tracker, "sync_target", lambda k, s: NotionSync("db1", http=http))
    msg = tracker.sync(t, "notion", {"notion_database_id": "db1"})
    assert msg.startswith("Stopped") and "Not retried" in msg and len(api.calls) == 1


def test_airtable_sync(tmp_path, monkeypatch):
    monkeypatch.setenv("AIRTABLE_TOKEN", "x")
    t = CsvTracker(tmp_path / "t.csv")
    t.add([{"company": f"Employer {i}", "title": "Warehouse Associate"} for i in range(13)])
    api = FakeApi()
    s = AirtableSync("app1", events_table="events", http=Http(min_interval=0, opener=api))
    st = s.push(t.rows(), t.events())
    assert st["inserted"] == 13 and st["events"] == 13
    assert sum(1 for m, u, _ in api.calls if u.endswith("/applications")) == 2  # 10 + 3
    st = s.push(t.rows(), t.events())
    assert st["inserted"] == 0 and st["updated"] == 13 and st["events"] == 0


def test_sync_target_needs_settings():
    with pytest.raises(TrackerError):
        tracker.sync_target("google sheets", {})
    with pytest.raises(TrackerError):
        tracker.sync_target("airtable", {})
    assert isinstance(tracker.sync_target("notion", {"notion_database_id": "x"}), NotionSync)


# ---------------------------------------------------------------- dashboard

def _sent_rows(n, family, replies, today, days_ago=30):
    out = []
    for i in range(n):
        out.append({"id": f"{family}{i}", "company": f"C{i}", "title": "T", "family": family, "status": "submitted",
                    "submitted_at": (today - timedelta(days=days_ago)).isoformat(),
                    "reply_at": (today - timedelta(days=2)).isoformat() if i < replies else "", "verified": "yes" if i % 2 else "no"})
    return out


def test_dashboard_sections_and_maturity():
    today = date(2026, 12, 16)
    rows = (_sent_rows(22, "mla", 5, today) + _sent_rows(8, "trades", 4, today)
            + [{"id": "x", "company": "Acme <script>", "title": "Lead", "status": "needs_you", "needs_you": "essay question"},
               {"id": "y", "company": "New", "title": "Fresh", "status": "submitted", "submitted_at": today.isoformat()}])
    page = dashboard.render(rows, [{"company": "B", "title": "U", "fit_score": 8, "url": "javascript:alert(1)"}], "Sam",
                            today=today, goal_per_week=5)
    assert "<script" not in page and "javascript:" not in page and "Acme &lt;script&gt;" in page
    for h in ("Needs you", "Today's matches", "Follow-ups due", "Pipeline", "Weekly pace", "Reply rate by role family"):
        assert h in page
    assert "23%" in page  # mla: 5 of 22 matured
    assert "8 of 20 needed" in page and "50%" not in page  # trades too small to show a rate
    assert "This week: 1 of 5" in page and "http" not in page.split("<style>")[0]


def test_dashboard_write_and_settings(tmp_path):
    kw = dashboard.settings_from({"goal": {"applications_per_week": "12"}, "preferences": {"follow_up_days": "5"}},
                                 {"measure": {"mature_business_days": 8, "min_n_to_steer": 15}})
    assert kw == {"goal_per_week": 12, "mature_days": 8, "min_n": 15, "follow_days": 5}
    p = dashboard.write([], [], "", path=tmp_path / "d.html", **kw)
    assert "your goal of 12" in p.read_text() and "Nothing sent yet" in p.read_text()


# ---------------------------------------------------------------- tools

def test_interview_pack_uses_record_only(prof, job):
    prof.record.jobs[0].results.append("Cut costs about 40% (no source; estimate; NOT used in writing)")
    pack = {"interview_topics": ["lead routing"], "screening_questions": [{"key": "x", "ask": "Which CRMs have you run?"}],
            "keyword_weights": {"hubspot": 3, "marketo": 2, "welding": 3}}
    text = tools.interview_pack(prof, job, pack, fmt="video")
    assert "Your proof" in text and "40%" not in text and "Situation:" in text and "Result:" in text
    assert "brief" in text and "[source]" in text
    assert "Which CRMs have you run?" in text and "experience with hubspot" in text and "welding" not in text
    assert "Test the link" in text
    for s in tools.star_stories(prof, job):
        assert any(s["result"] == r for j in prof.record.jobs for r in j.results)


def test_reply_scaffolds():
    row = {"title": "Phlebotomist", "company": "Harbour Health", "submitted_at": "2026-12-01", "contact": "Dana Lee <dana@example.org>"}
    t = tools.reply_scaffold("follow_up", row, {"identity": {"preferred_name": "Sam"}})
    assert "2026-12-01" in t and "Hello Dana Lee," in t and "Sam" in t and "send it yourself" in t.lower()
    assert "[in your words:" in tools.reply_scaffold("interview", row)
    assert "Only you accept" in tools.reply_scaffold("accept", row)
    for k in tools.REPLY_SCAFFOLDS:
        assert "{" not in tools.reply_scaffold(k, row)
    assert tools.sort_replies([{"kind": "offer", "subject": "x"}, {"kind": "rejection"}])[0]["kind"] == "offer"


def test_offer_compare_and_counter():
    t, rows = tools.offer_compare([{"name": "A", "base": 70000}, {"name": "B", "base": 40, "unit": "hour"}])
    assert rows[0]["name"] == "B" and rows[0]["total"] == 83200
    offers = [{"name": "Clinic", "base": "62k", "bonus": "5%", "retirement_match": "4%", "benefits_value": 3000,
               "commute_minutes_day": 60, "commute_cost_day": 10, "onsite_days_week": 5, "signing_bonus": 2000},
              {"name": "Startup", "base": 60000, "equity_total": 40000, "vest_years": 4, "onsite_days_week": 0}]
    t, rows = tools.offer_compare(offers, floor=61000)
    c = next(r for r in rows if r["name"] == "Clinic")
    assert c["base_year"] == 62000 and c["bonus"] == 3100 and c["retirement"] == 2480 and c["commute_cost"] == 2400
    assert c["steady_total"] == 62000 + 3100 + 2480 + 3000 - 2400 and c["year_one_total"] == c["steady_total"] + 2000
    s = next(r for r in rows if r["name"] == "Startup")
    assert s["equity_per_year"] == 10000 and s["total"] == 60000 and "Under your floor" in t
    assert tools.offer_value({"base": 25, "unit": "hour", "shift_premium_hourly": 2, "hours_per_week": 36})["extra_pay"] == 3744
    txt = tools.counter_scaffold({"name": "Startup", "title": "Analyst", "base": 60000}, other_offers=offers[:1])
    assert "62,000" in txt and "written offer from Clinic" in txt and "+3%" in txt
    txt = tools.counter_scaffold({"name": "X", "base": 60000})
    assert "[in your words:" in txt and "market" in txt.lower()


def test_network_tracker(tmp_path):
    n = tools.NetworkTracker(tmp_path / "network.csv")
    a = n.add("Dana Lee", "referral", company="Harbour Health", relationship="former coworker")
    assert n.add("dana lee", "referral", company="harbour health")["id"] == a["id"]
    today = date(2026, 12, 10)
    r = n.update(a["id"], today=today, status="asked")
    assert r["asked_at"] == "2026-12-10" and r["follow_up_at"] == "2026-12-15"
    assert n.due(date(2026, 12, 16)) and "1 to nudge" in n.summary(date(2026, 12, 16))
    with pytest.raises(ValueError):
        n.update(a["id"], status="maybe")
    with pytest.raises(ValueError):
        n.add("X", "bribe")
    txt = tools.referral_ask_scaffold({"name": "Dana Lee", "ask_kind": "referral"}, {"title": "Phlebotomist", "company": "Harbour Health"})
    assert txt.startswith("Hi Dana,") and "Phlebotomist" in txt and "Send it yourself" in txt


def test_measure_and_pace(prof):
    today = date(2026, 12, 16)
    assert "Nothing to measure" in tools.measure([], today=today)
    rows = _sent_rows(25, "mla", 5, today) + _sent_rows(3, "trades", 1, today, days_ago=3)
    m = tools.measure(rows, today=today)
    assert "| mla | 25 | 25 | 5 | 20% |" in m and "too early (n=0" in m
    rr = tools.reply_rates(rows, "family", today)
    assert rr["matured"] == 25 and rr["buckets"][0]["mature_enough"]
    assert tools.business_days(date(2026, 12, 11), date(2026, 12, 14)) == 1  # Fri to Mon
    p = tools.pace(rows, {"goal": {"applications_per_week": 4}}, today)
    assert "This week" in p and "Last 4 weeks" in p
    assert tools.pace(rows, {"goal": {"applications_per_week": 4}, "preferences": {"guidance_level": "just_do_it"}},
                      today).count("\n") == 1
    wk = tools.weekly_counts(rows, today, 8)
    assert len(wk) == 8 and wk[-1]["week"] == "2026-12-14" and sum(w["sent"] for w in wk) == 28


def test_network_list_accepts_list_channels(prof):
    assert "Indeed" in tools.network_list(prof, {"channels": ["Indeed", "union dispatch"]})
