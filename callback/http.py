"""Polite HTTP for reading public job listings (stdlib only).

Rules baked in:
- read public pages and APIs only: no logins, no accounts, no CAPTCHA or bot-check bypass, no stealth;
- at least 1 second between requests to the same host (3 seconds on busy boards, 20 on government job
  banks), plus a little random jitter so requests do not land on a fixed beat;
- a run cap and a per-host cap;
- a 403, 429, WAF header or bot-check page marks the host blocked for the rest of the run, never retried.
  With `blocked_file` set, the block is remembered across runs for `blocked_days`;
- successful GETs are cached in memory for the run, and on disk when `cache_dir` is set. Other methods are
  cached only when the caller passes use_cache=True (a read-only POST search); writes never are.
"""
from __future__ import annotations

import gzip
import hashlib
import json
import random
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlencode, urlparse

UA = "Mozilla/5.0 (compatible; Callback job search; +https://github.com/) Python-urllib"
SLOW_HOSTS = ("jobbank.gc.ca", "usajobs.gov", "findajob.dwp.gov.uk", "governmentjobs.com", "apsjobs.gov.au",
              "workforceaustralia.gov.au", "civilservicejobs.service.gov.uk", "hrsmart.com")
BUSY_HOSTS = ("jobs.nhs.uk", "remoteok.com", "remotive.com", "himalayas.app", "jobicy.com", "weworkremotely.com",
              "charityvillage.com", "api.adzuna.com", "jooble.org", "arbeitnow.com")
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
    cached: bool = False

    @property
    def status_code(self) -> int:
        return self.status

    @property
    def text(self) -> str:
        ctype = self.headers.get("content-type", "")
        enc = "utf-8"
        if "charset=" in ctype:
            enc = ctype.split("charset=")[-1].split(";")[0].strip().strip('"') or "utf-8"
        try:
            return self.body.decode(enc, errors="replace")
        except LookupError:
            return self.body.decode("utf-8", errors="replace")

    def json(self) -> Any:
        return json.loads(self.text)


@dataclass
class Http:
    min_interval: float = 1.0
    busy_interval: float = 3.0
    slow_interval: float = 20.0
    jitter: float = 0.3                 # up to +30% on each wait
    max_requests: int = 1500
    per_host_cap: int = 300
    timeout: float = 20.0
    deny_hosts: set = field(default_factory=set)
    host_intervals: dict = field(default_factory=dict)  # host suffix -> seconds, overrides the defaults
    cache_dir: Any = None               # folder for an on-disk GET cache; None keeps the cache in memory only
    cache_ttl: float = 6 * 3600
    blocked_file: Any = None            # JSON file that remembers blocked hosts between runs
    blocked_days: float = 3.0
    opener: Any = None  # injectable for tests: callable(Request, timeout) -> (status, headers, body)
    sleeper: Any = None  # injectable for tests: callable(seconds)

    def __post_init__(self):
        self._lock = threading.Lock()
        self._next: dict[str, float] = {}
        self._count: dict[str, int] = {}
        self._mem: dict[str, tuple[float, Response]] = {}
        self.total = 0
        self.cache_hits = 0
        self.blocked: dict[str, str] = {}
        self._load_blocked()

    # ------------------------------------------------------------ pacing
    def interval_for(self, host: str) -> float:
        for suffix, sec in self.host_intervals.items():
            if host.endswith(suffix):
                return float(sec)
        if any(host.endswith(h) for h in SLOW_HOSTS):
            return self.slow_interval
        if any(host.endswith(h) for h in BUSY_HOSTS):
            return max(self.busy_interval, self.min_interval)
        return self.min_interval

    def _reserve(self, host: str) -> float:
        with self._lock:
            if host in self.deny_hosts or any(host.endswith("." + d) for d in self.deny_hosts):
                raise Blocked(f"{host} is on the deny list")
            if host in self.blocked:
                raise Blocked(f"{host} blocked earlier: {self.blocked[host]}")
            if self.total >= self.max_requests:
                raise CapReached(f"run cap of {self.max_requests} requests reached")
            if self._count.get(host, 0) >= self.per_host_cap:
                raise CapReached(f"per-site cap of {self.per_host_cap} requests reached for {host}")
            now = time.monotonic()
            slot = max(now, self._next.get(host, 0.0))
            gap = self.interval_for(host)
            if gap and self.jitter:
                gap *= 1 + random.uniform(0, self.jitter)
            self._next[host] = slot + gap
            self._count[host] = self._count.get(host, 0) + 1
            self.total += 1
            return slot - now

    # ------------------------------------------------------------ blocked memory
    def _load_blocked(self) -> None:
        if not self.blocked_file:
            return
        p = Path(self.blocked_file)
        try:
            data = json.loads(p.read_text())
        except (OSError, ValueError):
            return
        cutoff = time.time() - self.blocked_days * 86400
        for host, rec in (data or {}).items():
            if isinstance(rec, dict) and float(rec.get("at", 0)) >= cutoff:
                self.blocked[host] = f"{rec.get('why', 'blocked')} (remembered from an earlier run)"

    def mark_blocked(self, host: str, why: str) -> None:
        with self._lock:
            self.blocked.setdefault(host, why)
            if not self.blocked_file:
                return
            p = Path(self.blocked_file)
            try:
                data = json.loads(p.read_text()) if p.exists() else {}
            except (OSError, ValueError):
                data = {}
            data[host] = {"why": why, "at": time.time()}
            try:
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(json.dumps(data, indent=1))
            except OSError:
                pass

    # ------------------------------------------------------------ cache
    @staticmethod
    def _key(method: str, url: str, body: bytes | None) -> str:
        return hashlib.sha1(f"{method} {url} ".encode() + (body or b"")).hexdigest()

    def _cache_get(self, key: str) -> Response | None:
        now = time.time()
        hit = self._mem.get(key)
        if hit and now - hit[0] < self.cache_ttl:
            return hit[1]
        if self.cache_dir:
            meta = Path(self.cache_dir) / f"{key}.json"
            try:
                m = json.loads(meta.read_text())
                if now - float(m["at"]) < self.cache_ttl:
                    body = (Path(self.cache_dir) / f"{key}.body").read_bytes()
                    r = Response(m["url"], int(m["status"]), m["headers"], body, cached=True)
                    self._mem[key] = (float(m["at"]), r)
                    return r
            except (OSError, ValueError, KeyError):
                return None
        return None

    def _cache_put(self, key: str, r: Response) -> None:
        now = time.time()
        self._mem[key] = (now, Response(r.url, r.status, r.headers, r.body, cached=True))
        if self.cache_dir:
            d = Path(self.cache_dir)
            try:
                d.mkdir(parents=True, exist_ok=True)
                (d / f"{key}.body").write_bytes(r.body)
                (d / f"{key}.json").write_text(json.dumps({"at": now, "url": r.url, "status": r.status,
                                                           "headers": r.headers}))
            except OSError:
                pass

    # ------------------------------------------------------------ transport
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
                headers: dict | None = None, check_bot: bool = True, ok404: bool = False,
                use_cache: bool | None = None, **_ignored) -> Response:
        # Only GETs are cached unless a caller opts in (a POST search that only reads). Writes never are.
        use_cache = (method.upper() == "GET") if use_cache is None else use_cache
        if params:
            params = {k: v for k, v in params.items() if v not in (None, "")}
            if params:
                url = url + ("&" if "?" in url else "?") + urlencode(params, doseq=True)
        host = (urlparse(url).hostname or "").lower()
        body = None
        h = {"User-Agent": UA, "Accept-Language": "en;q=0.9", "Accept-Encoding": "gzip"}
        h.update(headers or {})
        if data is not None:
            if isinstance(data, (dict, list)):
                body = json.dumps(data).encode()
                h.setdefault("Content-Type", "application/json")
            elif isinstance(data, str):
                body = data.encode()
            else:
                body = data
        key = self._key(method, url, body)
        if use_cache:
            hit = self._cache_get(key)
            if hit is not None:
                self.cache_hits += 1
                return hit
        wait = self._reserve(host)
        if wait > 0:
            (self.sleeper or time.sleep)(wait)
        req = urllib.request.Request(url, data=body, headers=h, method=method)
        status, rh, raw = self._open(req)
        rh = {str(k).lower(): v for k, v in (rh or {}).items()}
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
        if use_cache and status == 200:
            self._cache_put(key, resp)
        return resp

    def get(self, url: str, **kw) -> Response:
        return self.request("GET", url, **kw)

    def get_json(self, url: str, **kw) -> Any:
        hdr = {"Accept": "application/json"}
        hdr.update(kw.pop("headers", {}) or {})
        kw.setdefault("check_bot", False)
        return self.get(url, headers=hdr, **kw).json()

    def post_json(self, url: str, payload: Any, **kw) -> Any:
        hdr = {"Accept": "application/json", "Content-Type": "application/json"}
        hdr.update(kw.pop("headers", {}) or {})
        return self.request("POST", url, data=payload, headers=hdr, check_bot=False, **kw).json()

    def stats(self) -> dict:
        return {"requests": self.total, "cache_hits": self.cache_hits, "per_host": dict(self._count),
                "blocked": dict(self.blocked)}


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


def for_person(me_dir, **kw) -> Http:
    """An Http whose cache and blocked-host memory live in the person's own (gitignored) me/ folder."""
    base = Path(me_dir) / ".cache"
    kw.setdefault("cache_dir", base / "http")
    kw.setdefault("blocked_file", base / "blocked-hosts.json")
    return Http(**kw)
