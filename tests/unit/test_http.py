import pytest

from callback.http import Blocked, CapReached, Http


def opener_for(status=200, body=b'{"ok": 1}', headers=None):
    calls = []

    def op(req, timeout):
        calls.append(req.full_url)
        return status, headers or {"content-type": "application/json"}, body
    return op, calls


def test_get_json_and_caps():
    op, calls = opener_for()
    h = Http(min_interval=0, opener=op, max_requests=2)
    assert h.get_json("https://a.example/x") == {"ok": 1}
    h.get("https://a.example/y")
    with pytest.raises(CapReached):
        h.get("https://a.example/z")


def test_403_blocks_host_without_retry():
    op, calls = opener_for(status=403, body=b"no")
    h = Http(min_interval=0, opener=op)
    with pytest.raises(Blocked):
        h.get("https://b.example/1")
    with pytest.raises(Blocked):
        h.get("https://b.example/2")
    assert len(calls) == 1


def test_bot_page_blocks():
    op, _ = opener_for(body=b"<html><title>Attention Required! | Cloudflare</title></html>", headers={"content-type": "text/html"})
    h = Http(min_interval=0, opener=op)
    with pytest.raises(Blocked):
        h.get("https://c.example/")


def test_government_hosts_are_slow():
    h = Http()
    assert h.interval_for("www.jobbank.gc.ca") == 20 and h.interval_for("api.lever.co") == 1
