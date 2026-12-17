"""A routed opener for callback.http.Http, so source tests never touch the network."""
import json
from pathlib import Path

from callback.http import Http

FIX = Path(__file__).parent / "fixtures" / "sources"


def fixture(name: str) -> str:
    return (FIX / name).read_text(encoding="utf-8")


def make(routes: dict, **kw):
    """routes: {url substring: body | (status, body) | (status, body, headers)}. Longest match wins.
    dict/list bodies are sent as JSON. Unmatched URLs answer 404."""
    calls = []

    def op(req, timeout):
        url = req.full_url
        calls.append((req.get_method(), url, req.data))
        hits = [k for k in routes if k in url]
        if not hits:
            return 404, {"content-type": "text/plain"}, b"not found"
        val = routes[max(hits, key=len)]
        status, headers = 200, None
        if isinstance(val, tuple):
            status, headers, val = val[0], (val[2] if len(val) > 2 else None), val[1]
        if isinstance(val, (dict, list)):
            body, ctype = json.dumps(val).encode(), "application/json"
        else:
            text = str(val)
            ctype = "application/xml" if text.lstrip().startswith("<?xml") or text.lstrip().startswith("<rss") else "text/html"
            body = text.encode()
        return status, headers or {"content-type": ctype}, body

    h = Http(min_interval=0, busy_interval=0, slow_interval=0, jitter=0, opener=op, **kw)
    return h, calls
