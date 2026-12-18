"""Crash recovery for tab filling (callback/fill/recover.py): detection, bounded retries, resume on the same page,
the open-tab cap and the progress status. Fakes only: no browser."""
from callback.fill import recover
from callback.fill.progress import Progress
from callback.fill.cdp import CDPError

NOSLEEP = lambda s: None  # noqa: E731


def test_is_crash_wordings():
    for msg in ("Page crashed", "Target page, context or browser has been closed", "Target closed",
                "Session with given id not found", "No target with given id found", "websocket closed by browser"):
        assert recover.is_crash(CDPError(msg)), msg
    assert not recover.is_crash(CDPError("page script failed: x is undefined"))


class FakeBrowser:
    def __init__(self, alive=()):
        self.alive = set(alive)
        self.closed, self.attached = [], []
        self.events = []

    def targets(self):
        return [{"id": t} for t in self.alive]

    def attach(self, tid):
        self.attached.append(tid)
        return f"tab:{tid}"

    def call(self, method, params=None, *a):
        if method == "Target.closeTarget":
            self.closed.append(params["targetId"])
            self.alive.discard(params["targetId"])


def scripted(outcomes):
    calls = []

    def fill_one(browser, item, answers, log_path, progress, max_steps, store, reuse_tab=None):
        calls.append(reuse_tab)
        r = dict(outcomes[len(calls) - 1])
        return {"id": item["id"], "company": "Example Co", "title": "Role", **r}
    return fill_one, calls


def test_retry_then_success_records_recovering(tmp_path):
    prog = Progress(tmp_path)
    b = FakeBrowser(alive={"T1"})
    fo, calls = scripted([{"crashed": True, "tab": "T1", "reasons": ["tab lost: Page crashed"]},
                          {"verdict": "Just Submit", "tab": "T2", "reasons": []}])
    res = recover.fill_with_recovery(b, {"id": "7"}, {}, fo, prog, retries=2, sleep=NOSLEEP)
    assert res["verdict"] == "Just Submit" and res["attempts"] == 2
    assert b.closed == ["T1"] and calls == [None, None]  # a crashed renderer is closed, the posting reopened
    verdicts = [e["verdict"] for e in prog.entries()]
    assert verdicts == ["Recovering", "Just Submit"]
    assert "attempt 2 of 3" in prog.entries()[0]["reasons"][0]
    assert "Recovering" not in prog.md.read_text() or "Just Submit" in prog.md.read_text()


def test_closed_session_resumes_on_same_page(tmp_path):
    b = FakeBrowser(alive={"T1"})
    fo, calls = scripted([{"crashed": True, "tab": "T1", "reasons": ["tab lost: Target closed"]},
                          {"verdict": "Needs you", "tab": "T1", "reasons": ["x: still empty"]}])
    res = recover.fill_with_recovery(b, {"id": "8"}, {}, fo, Progress(tmp_path), retries=1, sleep=NOSLEEP)
    assert calls == [None, "tab:T1"] and res["verdict"] == "Needs you" and not b.closed


def test_bounded_retries_then_person(tmp_path):
    b = FakeBrowser()
    fo, calls = scripted([{"crashed": True, "tab": None, "reasons": ["Page crashed"]}] * 5)
    res = recover.fill_with_recovery(b, {"id": "9"}, {}, fo, Progress(tmp_path), retries=2, sleep=NOSLEEP)
    assert len(calls) == 3 and res["verdict"] == "Needs you" and "crashed 3 times" in res["reasons"][0]
    assert "crashed" not in res


def test_crashed_event_detected():
    class T:
        session, target_id = "S1", "T1"
        b = FakeBrowser()
    t = T()
    assert not recover.crashed(t)
    t.b.events.append({"method": "Inspector.targetCrashed", "sessionId": "S1", "params": {}})
    assert recover.crashed(t)


def test_tab_cap_holds_the_rest(tmp_path, monkeypatch):
    from callback import fill
    prog = Progress(tmp_path)
    for i in range(2):
        prog.record({"id": f"o{i}", "tab": f"T{i}", "verdict": "Needs you"})
    prog.record({"id": "done", "tab": "T9", "verdict": "Submitted"})
    b = FakeBrowser(alive={"T0", "T1", "T9"})
    b.close = lambda: None
    seen = []
    monkeypatch.setattr(fill, "fill_one", lambda br, it, *a, **k: seen.append(it["id"]) or b.alive.add("N" + it["id"]) or {"id": it["id"], "verdict": "Just Submit", "tab": "N" + it["id"]})
    res = fill.run_fill({}, [{"id": "a"}, {"id": "b"}], progress=prog, pause=0, max_tabs=3, browser=b)
    assert seen == ["a"]  # 2 open + a = 3 = the cap; b waits
    assert res[1]["verdict"] == "Waiting" and recover.max_tabs(None) >= 1


def test_tab_cap_waiting_verdict(tmp_path):
    from callback import fill
    prog = Progress(tmp_path)
    prog.record({"id": "o1", "tab": "T1", "verdict": "Needs you"})
    b = FakeBrowser(alive={"T1"})
    res = fill.run_fill({}, [{"id": "a"}], progress=prog, pause=0, max_tabs=1, browser=b)
    assert res[0]["verdict"] == "Waiting" and "cap 1" in res[0]["reasons"][0]
    assert "Waiting: 1" in fill.table(res)
