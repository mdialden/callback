import json

import pytest

from callback.http import Blocked, Http


def opener(status=200, body=b'{"ok": 1}', headers=None):
    calls = []

    def op(req, timeout):
        calls.append(req.full_url)
        return status, headers or {"content-type": "application/json"}, body
    return op, calls


def test_memory_cache_skips_second_request():
    op, calls = opener()
    h = Http(min_interval=0, jitter=0, opener=op)
    h.get_json("https://a.example/x")
    r = h.get("https://a.example/x")
    assert len(calls) == 1 and r.cached and h.cache_hits == 1
    h.get("https://a.example/x", use_cache=False)
    assert len(calls) == 2


def test_disk_cache_survives_a_new_instance(tmp_path):
    op, calls = opener()
    Http(min_interval=0, opener=op, cache_dir=tmp_path).get("https://a.example/y")
    h2 = Http(min_interval=0, opener=op, cache_dir=tmp_path)
    assert h2.get_json("https://a.example/y") == {"ok": 1}
    assert len(calls) == 1


def test_cache_expires(tmp_path):
    op, calls = opener()
    h = Http(min_interval=0, opener=op, cache_ttl=0)
    h.get("https://a.example/z")
    h.get("https://a.example/z")
    assert len(calls) == 2


def test_errors_are_not_cached():
    op, calls = opener(status=500, body=b"oops")
    h = Http(min_interval=0, opener=op)
    for _ in range(2):
        with pytest.raises(Exception):
            h.get("https://a.example/e")
    assert len(calls) == 2


def test_blocked_hosts_are_remembered_between_runs(tmp_path, monkeypatch):
    f = tmp_path / "blocked.json"
    op, calls = opener(status=429, body=b"slow down")
    with pytest.raises(Blocked):
        Http(min_interval=0, opener=op, blocked_file=f).get("https://busy.example/1")
    assert "busy.example" in json.loads(f.read_text())
    h2 = Http(min_interval=0, opener=op, blocked_file=f)
    with pytest.raises(Blocked, match="earlier run"):
        h2.get("https://busy.example/2")
    assert len(calls) == 1
    at = json.loads(f.read_text())["busy.example"]["at"]
    monkeypatch.setattr("callback.http.time.time", lambda: at)  # the clock on Windows can stand still for a moment
    h3 = Http(min_interval=0, opener=op, blocked_file=f, blocked_days=0)
    assert "busy.example" not in h3.blocked


def test_waf_header_blocks():
    op, _ = opener(headers={"content-type": "text/html", "cf-mitigated": "challenge"}, body=b"<html></html>")
    h = Http(min_interval=0, opener=op)
    with pytest.raises(Blocked):
        h.get("https://waf.example/")
    assert "waf.example" in h.blocked


def test_pacing_jitter_and_overrides():
    waits = []
    op, _ = opener()
    h = Http(min_interval=1.0, jitter=0.5, opener=op, sleeper=waits.append, host_intervals={"slow.example": 5})
    assert h.interval_for("x.slow.example") == 5
    assert h.interval_for("remoteok.com") == 3.0 and h.interval_for("www.jobbank.gc.ca") == 20
    h.get("https://p.example/1")
    h.get("https://p.example/2")
    assert len(waits) == 1 and 1.0 <= waits[0] <= 1.5 + 0.05


def test_deny_list_covers_subdomains_and_empty_params_dropped():
    op, calls = opener()
    h = Http(min_interval=0, opener=op, deny_hosts={"never.example"})
    with pytest.raises(Blocked):
        h.get("https://jobs.never.example/")
    h.get("https://ok.example/s", params={"q": "cook", "where": "", "x": None})
    assert calls[-1] == "https://ok.example/s?q=cook"


def test_stats():
    op, _ = opener()
    h = Http(min_interval=0, opener=op)
    h.get("https://s.example/1")
    assert h.stats()["per_host"] == {"s.example": 1}


def test_post_is_not_cached_unless_asked():
    op, calls = opener()
    h = Http(min_interval=0, opener=op)
    h.post_json("https://w.example/api", {"a": 1})
    h.post_json("https://w.example/api", {"a": 1})
    assert len(calls) == 2
    h.request("POST", "https://w.example/search", data={"q": 1}, use_cache=True)
    h.request("POST", "https://w.example/search", data={"q": 1}, use_cache=True)
    assert len(calls) == 3


def test_for_person_keeps_memory_in_me(tmp_path):
    from callback.http import for_person
    h = for_person(tmp_path, min_interval=0)
    assert str(h.cache_dir).startswith(str(tmp_path)) and str(h.blocked_file).endswith("blocked-hosts.json")
