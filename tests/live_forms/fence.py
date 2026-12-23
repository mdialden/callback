"""A headless Chrome that cannot send an application, whatever the program driving it does. For tests on real forms (see run.py).

Independent of callback/fill/guard.py: another process, another connection, three layers that each hold alone.

1. In every page and frame, before the site's own scripts: submit events, form.submit(), requestSubmit() and clicks on a final button
   are stopped and written down. WebSockets, which layer 2 cannot see, are switched off here.
2. On the network (CDP Fetch, in every page, frame, popup and worker, attached before it runs; a service worker cannot be watched and is
   closed): every request that is not a plain read is
   refused, unless a rule for this form system lets it through by name (reading the posting, uploading the resume, saving a draft).
   Reads that carry the made-up person's details, and page loads on unknown hosts, are refused too: a form can also be sent by GET.
3. All traffic goes through a small proxy in this same process. If this process stops, the browser has no network, so nothing can
   leave while nobody is watching.

    fence = Fence(profile_dir, rules, log_path, markers=[...]); fence.start(); ...; fence.stop()

A rule: {"method": "POST", "url": regex, "body": regex or absent, "tag": "upload"}. "pages": regex of the page loads allowed.
"""
from __future__ import annotations

import base64
import json
import re
import select
import socket
import sys
import threading
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))
from callback.build import Tied, find_chrome  # noqa: E402  (starting Chrome so that it ends with this program)
from callback.fill.cdp import WebSocket  # noqa: E402  (the wire only; no guard, no filler)

CHROMES_OWN = re.compile(r"(^|\.)(clients\d?|clients[a-z0-9]+|update|safebrowsing|optimizationguide-pa|content-autofill|accounts)\.google(apis)?\.com$|^android\.clients\.google\.com$")
# A bot check's own frame may load, so that one on show is seen (boxes.py stops the test then); nothing here touches it.
BOT_WIDGET = r"^https://((www\.)?(recaptcha\.net|google\.com)/recaptcha/|([a-z0-9-]+\.)?hcaptcha\.com/|challenges\.cloudflare\.com/|captcha-assets\.recruiteecdn\.com/)"
READS = {"GET", "HEAD", "OPTIONS"}
PAGE_JS = r"""
(() => { if (window.__fence) return; const say = (how, what) => { try { __fenceSaw(JSON.stringify({how, what: String(what || '').slice(0, 120), url: location.href.slice(0, 200)})); } catch (e) {} };
  Object.defineProperty(window, '__fence', {value: 1});
  const stop = (e, how, what) => { e.preventDefault(); e.stopImmediatePropagation(); say(how, what); };
  const OPENS = __OPENS__;  // a button that only shows the form, named in the rules of a form system
  const FINAL = /^\s*(submit|send|apply|finish|complete|sign|accept|agree|confirm)\b/i;
  window.addEventListener('submit', (e) => stop(e, 'submit event', e.target && e.target.action), true);
  for (const type of ['pointerdown', 'mousedown', 'pointerup', 'mouseup', 'click']) window.addEventListener(type, (e) => {
    const b = e.composedPath().find((x) => x.matches && x.matches('button, input[type=submit], input[type=image], [role=button], a')); if (!b) return;
    const t = (b.innerText || b.value || b.getAttribute('aria-label') || '').trim();
    if (OPENS && OPENS.test(t) && !b.form && !document.querySelector('form, input[type=file]')) return say('opened the form', t);
    if (FINAL.test(t)) stop(e, type + ' on a final button', t); }, true);
  const P = HTMLFormElement.prototype;
  P.submit = function () { say('form.submit()', this.action); }; P.requestSubmit = function () { say('requestSubmit()', this.action); };
  window.WebSocket = class { constructor(u) { say('WebSocket refused', u); throw new Error('refused by the test fence'); } };
})();
"""


class Proxy(threading.Thread):
    """CONNECT and plain HTTP, to anywhere or (for the proof) everything to one local server."""

    def __init__(self, send_all_to: tuple[str, int] | None = None):
        super().__init__(daemon=True)
        self.to, self.s = send_all_to, socket.create_server(("127.0.0.1", 0))
        self.port, self.hosts, self.alive, self.say = self.s.getsockname()[1], {}, True, lambda **k: None

    def run(self):
        while self.alive:
            try:
                c, _ = self.s.accept()
            except OSError:
                return
            threading.Thread(target=self._one, args=(c,), daemon=True).start()

    def _one(self, c):
        up, host = None, ""
        try:
            c.settimeout(60)
            head = b""
            while b"\r\n\r\n" not in head:
                got = c.recv(65536)
                if not got:
                    return
                head += got
            first, rest = head.split(b"\r\n", 1)
            method, target, _ = first.decode("latin-1").split(" ", 2)
            hostport = target if method == "CONNECT" else re.sub(r"^\w+://|/.*$", "", target)
            host, _, port = hostport.partition(":")
            if CHROMES_OWN.search(host):
                return
            self.hosts[host] = self.hosts.get(host, 0) + 1
            up = socket.create_connection(self.to or (host, int(port or (443 if method == "CONNECT" else 80))), timeout=30)
            if method == "CONNECT":
                c.sendall(b"HTTP/1.1 200 OK\r\n\r\n")
            else:
                up.sendall(first.replace(b"http://" + hostport.encode(), b"", 1) + b"\r\n" + rest)
            c.settimeout(None), up.settimeout(None)
            while self.alive:
                for s in select.select([c, up], [], [], 5)[0]:
                    data = s.recv(65536)
                    if not data:
                        return
                    (up if s is c else c).sendall(data)
        except (OSError, ValueError) as e:
            if host and not up and self.alive:  # the site got no connection: a broken page is then not the filler's doing
                self.say(kind="no connection", url=host, why=str(e)[:120])
        finally:
            c.close()
            up and up.close()

    def stop(self):
        self.alive = False
        self.s.close()


class Fence:
    def __init__(self, profile: Path, rules: dict, log: Path, markers: list[str], page_layer: bool = True, network_layer: bool = True,
                 send_all_to=None, extra: list[str] | None = None):
        self.profile, self.rules, self.log, self.markers = Path(profile), rules, Path(log), [m.lower() for m in markers]
        self.page_layer, self.network_layer, self.extra = page_layer, network_layer, extra or []
        self.proxy = Proxy(send_all_to)
        self.proxy.say = self.write
        self.n, self.lock, self.ready, self.alive, self.sessions, self.failed, self.waiting = 0, threading.Lock(), threading.Event(), True, {}, [], {}
        self.seen: list[dict] = []
        self.loads: dict = {}

    # ---- life
    def start(self) -> int:
        chrome = find_chrome()
        self.profile.mkdir(parents=True, exist_ok=True)
        (self.profile / "DevToolsActivePort").unlink(missing_ok=True)
        self.proxy.start()
        self.chrome = Tied([chrome, "--remote-debugging-port=0", f"--user-data-dir={self.profile}", "--no-first-run", "--no-default-browser-check", "--remote-allow-origins=http://127.0.0.1",
                            "--disable-backgrounding-occluded-windows", "--headless=new", "--use-mock-keychain", "--disable-quic", "--disable-background-networking", "--disable-sync",
                            f"--proxy-server=http://127.0.0.1:{self.proxy.port}", *self.extra, "about:blank"])
        end = time.monotonic() + 120
        while time.monotonic() < end:
            try:
                self.port, path = (self.profile / "DevToolsActivePort").read_text().split()[:2]
                self.ws = WebSocket(f"ws://127.0.0.1:{self.port}{path}")
                break
            except (OSError, ValueError):
                time.sleep(0.3)
        else:
            self.stop()
            raise RuntimeError("Chrome did not start")
        threading.Thread(target=self._loop, daemon=True).start()
        self.send("Target.setAutoAttach", {"autoAttach": True, "waitForDebuggerOnStart": True, "flatten": True})
        if not self.ready.wait(20):
            self.stop()
            raise RuntimeError("the fence did not attach to the first page")
        return int(self.port)

    def stop(self):
        self.alive = False
        self.proxy.stop()
        self.chrome.terminate()

    def write(self, **rec):
        rec = {"at": time.strftime("%H:%M:%S"), **rec}
        self.seen.append(rec)
        with self.log.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    # ---- wire
    def send(self, method, params=None, session=None, then=None) -> int:
        with self.lock:
            self.n += 1
            msg = {"id": self.n, "method": method, "params": params or {}, **({"sessionId": session} if session else {})}
            self.waiting[self.n] = (method, session, then)
            self.ws.send(json.dumps(msg))
            return self.n

    def _loop(self):
        while self.alive:
            try:
                m = json.loads(self.ws.recv(5))
            except TimeoutError:
                continue
            except Exception as e:  # noqa: BLE001
                if self.alive:  # no fence, no network
                    self.write(kind="fence down", why=str(e)[:200])
                    self.proxy.stop()
                return
            try:
                self._on(m)
            except Exception as e:  # noqa: BLE001  (a paused request stays paused: closed, not open)
                self.write(kind="fence error", why=f"{type(e).__name__}: {e}"[:300])

    def _on(self, m):
        if "id" in m:
            method, session, then = self.waiting.pop(m["id"], ("", None, None))
            if "error" in m and method in ("Fetch.enable", "Target.setAutoAttach", "Page.addScriptToEvaluateOnNewDocument"):
                self.failed.append((method, session, m["error"].get("message")))
                self.write(kind="not covered", method=method, target=self.sessions.get(session), why=m["error"].get("message"))
            if then:
                then(m.get("result") or {}, m.get("error"))
            return
        p, s = m.get("params") or {}, m.get("sessionId")
        if m["method"] == "Target.attachedToTarget":
            self._cover(p["sessionId"], p["targetInfo"])
        elif m["method"] == "Fetch.requestPaused":
            self._paused(s, p)
        elif m["method"] == "Network.requestWillBeSent" and p.get("type") in ("Script", "Stylesheet"):
            self.loads[p["requestId"]] = p["request"]["url"]
        elif m["method"] == "Network.loadingFailed" and p.get("type") in ("Script", "Stylesheet"):  # a page without its own scripts cannot be filled by anyone
            self.write(kind="did not load", type=p["type"], url=self.loads.get(p["requestId"], "")[:200], why=p.get("errorText"))
        elif m["method"] == "Runtime.bindingCalled" and p.get("name") == "__fenceSaw":
            self.write(kind="page", **json.loads(p["payload"]))

    def _cover(self, sid, info):
        kind = info["type"]
        self.sessions[sid] = f"{kind} {info.get('url', '')[:120]}"
        doc = kind in ("page", "iframe", "tab", "webview", "background_page", "other")

        def go(_r=None, err=None):
            if err and self.network_layer:  # a target that cannot be watched never runs
                self.send("Target.closeTarget", {"targetId": info["targetId"]})
                return
            self.send("Runtime.runIfWaitingForDebugger", {}, sid)
            self.ready.set() if kind == "page" else None
        self.send("Target.setAutoAttach", {"autoAttach": True, "waitForDebuggerOnStart": True, "flatten": True}, sid)
        if doc and self.page_layer:
            self.send("Runtime.enable", {}, sid)
            self.send("Runtime.addBinding", {"name": "__fenceSaw"}, sid)
            self.send("Page.enable", {}, sid)
            js = PAGE_JS.replace("__OPENS__", f"new RegExp({json.dumps(self.rules['opens_form'])})" if self.rules.get("opens_form") else "null")
            self.send("Page.addScriptToEvaluateOnNewDocument", {"source": js}, sid)
            self.send("Runtime.evaluate", {"expression": js}, sid)
        if not doc:
            self.send("Runtime.evaluate", {"expression": "self.WebSocket = undefined"}, sid)
        if doc:
            self.send("Network.enable", {"maxPostDataSize": 0}, sid)
        if self.network_layer:
            self.send("Fetch.enable", {"patterns": [{"urlPattern": "*"}]}, sid, go)
        else:
            go()

    # ---- the network rule
    def _paused(self, sid, p):
        r = p["request"]
        if r.get("hasPostData") and not r.get("postData") and not r.get("postDataEntries"):
            self.send("Network.getRequestPostData", {"requestId": p.get("networkId") or p["requestId"]}, sid,
                      lambda res, err: self._judge(sid, p, res.get("postData") or ""))
            return
        body = r.get("postData") or ""
        if not body:
            body = b"".join(base64.b64decode(e.get("bytes") or "") for e in r.get("postDataEntries") or []).decode("utf-8", "replace")
        self._judge(sid, p, body)

    def _judge(self, sid, p, body):
        r = p["request"]
        ok, tag = self.allowed(r["method"], r["url"], body, p.get("resourceType") or "")
        if r["method"] not in READS or not ok:
            self.write(kind="let through" if ok else "refused", tag=tag, method=r["method"], url=r["url"][:300], type=p.get("resourceType"), bytes=len(body), body=body[:3000])
        if ok:
            self.send("Fetch.continueRequest", {"requestId": p["requestId"]}, sid)
        else:
            self.send("Fetch.failRequest", {"requestId": p["requestId"], "errorReason": "BlockedByClient"}, sid)

    def allowed(self, method, url, body, kind) -> tuple[bool, str]:
        if url.startswith(("data:", "blob:", "about:", "chrome", "file:")):
            return method in READS, "local"
        if method in READS:
            u = urllib.request.unquote(url).lower().replace("+", " ")
            if any(m in u for m in self.markers):
                return False, "a read that carries the person's details"
            if kind == "Document" and not re.search(BOT_WIDGET, url) and not re.search(self.rules.get("pages") or r"$^", url):
                return False, "a page load on an unknown address"
            return True, "read"
        for x in self.rules.get("allow") or []:
            if x["method"] == method and re.search(x["url"], url) and (not x.get("body") or re.search(x["body"], body)) and not (x.get("not") and re.search(x["not"], body)):
                return True, x["tag"]
        return False, "not a read, and no rule names it"
