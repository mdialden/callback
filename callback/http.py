"""Polite HTTP for reading public job listings (stdlib only).

Rules baked in:
- read public pages and APIs only: no logins, no accounts, no CAPTCHA or bot-check bypass, no stealth;
- at least 1 second between requests to the same host (20 seconds on government job banks);
- a run cap and a per-host cap;
- a 403, 429, WAF header or bot-check page marks the host blocked for the rest of the run, never retried.
"""
from __future__ import annotations

import gzip
import json
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlencode, urlparse

UA = "Mozilla/5.0 (compatible; Callback job search; +https://github.com/) Python-urllib"
SLOW_HOSTS = ("jobbank.gc.ca", "usajobs.gov", "findajob.dwp.gov.uk", "governmentjobs.com", "apsjobs.gov.au")
BOT_MARKERS = ("cf-chl-", "challenge-platform", "captcha", "are you a robot", "px-captcha",
               "_incapsula_resource", "access denied</title>", "attention required! | cloudflare")


class Blocked(Exception):
    """The host refused automated access. It is not retried in this run."""


class CapReached(Exception):
    pass


@dataclass
class Response:
    url: str
    status: int
    headers: dict
    body: bytes

    @property
    def text(self) -> str:
        ctype = self.headers.get("content-type", "")
        enc = "utf-8"
        if "charset=" in ctype:
            enc = ctype.split("charset=")[-1].split(";")[0].strip() or "utf-8"
        return self.body.decode(enc, errors="replace")

    def json(self) -> Any:
        return json.loads(self.text)


@dataclass
class Http:
    min_interval: float = 1.0
    slow_interval: float = 20.0
    max_requests: int = 1500
    per_host_cap: int = 300
    timeout: float = 20.0
    deny_hosts: set = field(default_factory=set)
    opener: Any = None  # injectable for tests: callable(Request, timeout) -> (status, headers, body)

    def __post_init__(self):
        self._lock = threading.Lock()
        self._next: dict[str, float] = {}
        self._count: dict[str, int] = {}
        self.total = 0
        self.blocked: dict[str, str] = {}

    def interval_for(self, host: str) -> float:
        return self.slow_interval if any(host.endswith(h) for h in SLOW_HOSTS) else self.min_interval

    def _reserve(self, host: str) -> float:
        with self._lock:
            if host in self.deny_hosts:
                raise Blocked(f"{host} is on the deny list")
            if host in self.blocked:
                raise Blocked(f"{host} blocked earlier in this run: {self.blocked[host]}")
            if self.total >= self.max_requests:
                raise CapReached(f"run cap of {self.max_requests} requests reached")
            if self._count.get(host, 0) >= self.per_host_cap:
                raise CapReached(f"per-site cap of {self.per_host_cap} requests reached for {host}")
            now = time.monotonic()
            slot = max(now, self._next.get(host, 0.0))
            self._next[host] = slot + self.interval_for(host)
            self._count[host] = self._count.get(host, 0) + 1
            self.total += 1
            return slot - now

    def mark_blocked(self, host: str, why: str) -> None:
        with self._lock:
            self.blocked.setdefault(host, why)

    def _open(self, req: urllib.request.Request) -> tuple[int, dict, bytes]:
        if self.opener:
            return self.opener(req, self.timeout)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                body = r.read()
                headers = {k.lower(): v for k, v in r.headers.items()}
                status = r.status
        except urllib.error.HTTPError as e:
            body = e.read() if hasattr(e, "read") else b""
            headers = {k.lower(): v for k, v in (e.headers or {}).items()}
            status = e.code
        if headers.get("content-encoding") == "gzip":
            body = gzip.decompress(body)
        return status, headers, body

    def request(self, method: str, url: str, *, params: dict | None = None, data: Any = None,
                headers: dict | None = None, check_bot: bool = True, ok404: bool = False) -> Response:
        if params:
            url = url + ("&" if "?" in url else "?") + urlencode(params, doseq=True)
        host = (urlparse(url).hostname or "").lower()
        wait = self._reserve(host)
        if wait > 0:
            time.sleep(wait)
        h = {"User-Agent": UA, "Accept-Language": "en;q=0.9", "Accept-Encoding": "gzip"}
        h.update(headers or {})
        body = None
        if data is not None:
            if isinstance(data, (dict, list)):
                body = json.dumps(data).encode()
                h.setdefault("Content-Type", "application/json")
            elif isinstance(data, str):
                body = data.encode()
            else:
                body = data
        req = urllib.request.Request(url, data=body, headers=h, method=method)
        status, rh, raw = self._open(req)
        resp = Response(url, status, rh, raw)
        if rh.get("x-amzn-waf-action") or rh.get("cf-mitigated"):
            self.mark_blocked(host, "web firewall challenge")
            raise Blocked(f"{host}: web firewall challenge")
        if status in (403, 429):
            self.mark_blocked(host, f"HTTP {status}")
            raise Blocked(f"{host}: HTTP {status}")
        if check_bot and "html" in rh.get("content-type", "") and status in (200, 202, 503):
            head = resp.text[:6000].lower()
            if any(m in head for m in BOT_MARKERS) and len(raw) < 60000:
                self.mark_blocked(host, "bot check page")
                raise Blocked(f"{host}: bot check page")
        if status == 404 and ok404:
            return resp
        if status >= 400:
            raise urllib.error.HTTPError(url, status, f"HTTP {status}", None, None)
        return resp

    def get(self, url: str, **kw) -> Response:
        return self.request("GET", url, **kw)

    def get_json(self, url: str, **kw) -> Any:
        kw.setdefault("headers", {"Accept": "application/json"})
        kw.setdefault("check_bot", False)
        return self.get(url, **kw).json()

    def post_json(self, url: str, payload: Any, **kw) -> Any:
        hdr = {"Accept": "application/json", "Content-Type": "application/json"}
        hdr.update(kw.pop("headers", {}) or {})
        return self.request("POST", url, data=payload, headers=hdr, check_bot=False, **kw).json()


_DEFAULT: Http | None = None


def default() -> Http:
    global _DEFAULT
    if _DEFAULT is None:
        _DEFAULT = Http()
    return _DEFAULT


def reset(**kw) -> Http:
    global _DEFAULT
    _DEFAULT = Http(**kw)
    return _DEFAULT
