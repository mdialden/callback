"""A small Chrome DevTools Protocol client. Transport: a stdlib WebSocket (default, no packages), or a Node
bridge (`cdp_bridge.mjs`, Node 22+ built-in WebSocket) when CALLBACK_CDP_TRANSPORT=node or the stdlib
handshake fails. Enough to open tabs, run page scripts, click, type, set file inputs and read results.

Every click and key press goes through guard.check_click / guard.check_key first.
"""
from __future__ import annotations

import base64
import json
import os
import queue
import shutil
import subprocess
import socket
import struct
import threading
import time
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

from . import guard


class CDPError(Exception):
    pass


class WebSocket:
    def __init__(self, url: str, timeout: float = 30.0):
        u = urlparse(url)
        self.sock = socket.create_connection((u.hostname, u.port or 80), timeout=timeout)
        key = base64.b64encode(os.urandom(16)).decode()
        path = u.path + (("?" + u.query) if u.query else "")
        req = (f"GET {path} HTTP/1.1\r\nHost: {u.hostname}:{u.port}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
               f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n")
        self.sock.sendall(req.encode())
        resp = b""
        while b"\r\n\r\n" not in resp:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise CDPError("websocket handshake failed")
            resp += chunk
        if b" 101 " not in resp.split(b"\r\n", 1)[0]:
            raise CDPError("websocket handshake refused: " + resp.split(b"\r\n", 1)[0].decode(errors="replace"))
        self.buf = resp.split(b"\r\n\r\n", 1)[1]

    @staticmethod
    def encode(payload: bytes, opcode: int = 1) -> bytes:
        head = bytes([0x80 | opcode])
        n = len(payload)
        if n < 126:
            head += bytes([0x80 | n])
        elif n < 65536:
            head += bytes([0x80 | 126]) + struct.pack("!H", n)
        else:
            head += bytes([0x80 | 127]) + struct.pack("!Q", n)
        mask = os.urandom(4)
        return head + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(payload))

    def send(self, text: str) -> None:
        self.sock.sendall(self.encode(text.encode()))

    def _read(self, n: int, inside: bool = True) -> bytes:
        """n bytes. Between messages a quiet browser is a TimeoutError; inside one the rest is on its way, so a slow computer
        gets more time (losing half a message would lose the connection)."""
        slow = 0
        if inside and len(self.buf) < n:
            self.sock.settimeout(30)
        while len(self.buf) < n:
            try:
                chunk = self.sock.recv(65536)
            except (TimeoutError, socket.timeout):
                slow += 1
                if not inside:
                    raise
                if slow > 4:  # half a message and then nothing: what follows could not be read any more
                    raise CDPError("websocket closed: the browser stopped in the middle of an answer") from None
                continue
            if not chunk:
                raise CDPError("websocket closed")
            self.buf += chunk
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def recv(self, wait: float = 30) -> str:
        """The next message; TimeoutError when none begins within `wait` seconds."""
        self.sock.settimeout(max(0.05, min(30, wait)))
        parts = []
        while True:
            b1, b2 = self._read(2, inside=bool(parts) or bool(self.buf))
            fin, opcode = b1 & 0x80, b1 & 0x0F
            n = b2 & 0x7F
            if n == 126:
                n = struct.unpack("!H", self._read(2))[0]
            elif n == 127:
                n = struct.unpack("!Q", self._read(8))[0]
            mask = self._read(4) if b2 & 0x80 else None
            data = self._read(n)
            if mask:
                data = bytes(b ^ mask[i % 4] for i, b in enumerate(data))
            if opcode == 8:
                raise CDPError("websocket closed by browser")
            if opcode == 9:  # ping
                self.sock.sendall(self.encode(data, 10))
                continue
            if opcode in (0, 1, 2):
                parts.append(data)
                if fin:
                    return b"".join(parts).decode(errors="replace")

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass


class NodeBridge:
    """Same send/recv interface as WebSocket, relayed through `node cdp_bridge.mjs <ws-url>` (JSON lines)."""

    SCRIPT = Path(__file__).with_name("cdp_bridge.mjs")

    def __init__(self, url: str, node: str | None = None):
        node = node or shutil.which("node")
        if not node:
            raise CDPError("Node.js is not installed; the built-in Python transport is the only option here.")
        self.proc = subprocess.Popen([node, str(self.SCRIPT), url], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.PIPE, text=True, bufsize=1)
        first = self.proc.stdout.readline().strip()
        if first != "open":
            err = (self.proc.stderr.read() if self.proc.poll() is not None else "") or first
            raise CDPError("node bridge could not connect: " + err[:200])
        self.lines: queue.Queue = queue.Queue()
        threading.Thread(target=self._pump, daemon=True).start()  # a pipe has no timeout of its own

    def _pump(self) -> None:
        for line in self.proc.stdout:
            self.lines.put(line)
        self.lines.put("")

    def send(self, text: str) -> None:
        self.proc.stdin.write(text.replace("\n", " ") + "\n")
        self.proc.stdin.flush()

    def recv(self, wait: float = 30) -> str:
        try:
            line = self.lines.get(timeout=max(0.05, wait))
        except queue.Empty:
            raise TimeoutError from None
        if not line:
            self.lines.put("")
            raise CDPError("node bridge closed")
        return line

    def close(self):
        try:
            self.proc.terminate()
        except OSError:
            pass


def connect(url: str, transport: str | None = None):
    t = (transport or os.environ.get("CALLBACK_CDP_TRANSPORT") or "python").lower()
    if t == "node":
        return NodeBridge(url)
    try:
        return WebSocket(url)
    except (OSError, CDPError) as e:
        if shutil.which("node"):
            return NodeBridge(url)
        raise CDPError(f"could not reach the browser: {e}") from e


class Browser:
    """Connected to one Chrome on a debugging port. Each Tab is a page target."""

    def __init__(self, port: int, host: str = "127.0.0.1", transport: str | None = None):
        self.base = f"http://{host}:{port}"
        try:
            info = json.load(urllib.request.urlopen(self.base + "/json/version", timeout=20))
        except (TimeoutError, socket.timeout) as e:  # the browser on this computer, not the internet
            raise CDPError("the job-search browser is open but does not answer; the computer may be very busy. Try again in a minute") from e
        self.ws = connect(info["webSocketDebuggerUrl"], transport)
        self.mid = 0
        self.events: list[dict] = []
        self.ours: set[str] = set()  # sessions of tabs that Callback is filling now; every other tab may be in the person's hands

    def call(self, method: str, params: dict | None = None, session: str | None = None, timeout: float = 30) -> dict:
        self.mid += 1
        mine = self.mid
        msg = {"id": mine, "method": method, "params": params or {}}
        if session:
            msg["sessionId"] = session
        self.ws.send(json.dumps(msg))
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            try:
                data = json.loads(self.ws.recv(end - time.monotonic()))
            except (TimeoutError, socket.timeout):  # a busy computer: the page has not answered yet
                continue
            if data.get("id") == mine:
                if "error" in data:
                    raise CDPError(f"{method}: {data['error'].get('message')}")
                return data.get("result", {})
            if "method" in data:
                if len(self.events) < 500:
                    self.events.append(data)
                self._stuck(data, session)
        raise CDPError(f"{method}: timed out")

    def _stuck(self, ev: dict, session: str | None) -> None:
        """A message box stops a page: nothing asked of it is answered until the box is closed. In a tab Callback is filling, a notice is
        closed and a question gets Cancel, never OK. In any other tab the box is the person's. A crashed page never answers either."""
        s, m = ev.get("sessionId"), ev["method"]
        if m == "Page.javascriptDialogOpening":
            p = ev.get("params") or {}
            if s in self.ours:
                self.mid += 1  # its own number: the answer to the call in hand is still on its way
                self.ws.send(json.dumps({"id": self.mid, "method": "Page.handleJavaScriptDialog", "sessionId": s,
                                         "params": {"accept": p.get("type") in ("alert", "beforeunload")}}))
            elif s == session:
                raise CDPError(f"a message box is open on the page: \"{str(p.get('message'))[:120]}\". Close it, then go on")
        elif s == session and s and m == "Inspector.targetCrashed":
            raise CDPError("Page crashed")

    def targets(self) -> list[dict]:
        """Open page targets: [{id, url, title}] (used to find tabs lost since the last run)."""
        try:
            rows = json.load(urllib.request.urlopen(self.base + "/json/list", timeout=5))
        except OSError:
            return []
        return [{"id": r.get("id"), "url": r.get("url"), "title": r.get("title")} for r in rows if r.get("type") == "page"]

    def new_tab(self, url: str = "about:blank") -> "Tab":
        tid = self.call("Target.createTarget", {"url": url})["targetId"]
        return self.attach(tid)

    def attach(self, tid: str) -> "Tab":
        sid = self.call("Target.attachToTarget", {"targetId": tid, "flatten": True})["sessionId"]
        t = Tab(self, tid, sid)
        t.call("Page.enable")
        t.call("Inspector.enable")
        t.call("Runtime.enable")
        try:  # a background tab is 'hidden': Chrome drops mouse input there and dropdowns never open
            t.call("Emulation.setFocusEmulationEnabled", {"enabled": True})
        except CDPError:
            pass
        return t

    def close(self):
        self.ws.close()


# Finds an element tagged data-cb=<uid> in the page or a same-origin iframe, with the frame's offset.
FIND_JS = r"""
const __cbDocs = () => { const out = [{doc: document, ox: 0, oy: 0}];
  document.querySelectorAll('iframe').forEach(f => { try { const d = f.contentDocument; if (d && d.body) {
    const r = f.getBoundingClientRect(); out.push({doc: d, ox: r.left, oy: r.top}); } } catch (e) {} });
  return out; };
const __cbFind = (sel) => { for (const D of __cbDocs()) { const els = D.doc.querySelectorAll(sel);
  if (els.length) return {els: Array.from(els), D}; } return null; };
const __cbBox = (el) => (el.tagName === 'INPUT' && el.getAttribute('role') === 'combobox' && el.closest('.select__control, [class*=-control]')) || el;
const __cbDesc = (el, D) => { el.scrollIntoView({block: 'center', behavior: 'instant'}); const r = __cbBox(el).getBoundingClientRect();
  const lab = (el.id && el.ownerDocument.querySelector(`label[for="${CSS.escape(el.id)}"]`)) || el.closest('label');
  return {text: (el.innerText || el.value || '').replace(/\s+/g, ' ').trim().slice(0, 120), tag: el.tagName.toLowerCase(),
    type: (el.getAttribute('type') || (el.tagName === 'BUTTON' ? 'submit' : '') || '').toLowerCase(),
    role: el.getAttribute('role') || (el.getAttribute('aria-haspopup') ? 'listbox' : ''), aria: el.getAttribute('aria-label') || '',
    label: lab ? lab.innerText.replace(/\s+/g, ' ').trim().slice(0, 200) : '',
    x: D.ox + r.left + r.width / 2, y: D.oy + r.top + r.height / 2, w: r.width, h: r.height}; };
"""

ACTIVE_JS = r"""
(() => { let a = document.activeElement; try { while (a && a.tagName === 'IFRAME' && a.contentDocument) a = a.contentDocument.activeElement; } catch (e) {}
  if (!a) return {};
  return {tag: a.tagName.toLowerCase(), role: a.getAttribute('role') || '', autocomplete: a.getAttribute('aria-autocomplete') || '',
          combo: !!(a.closest && a.closest('[role=combobox],[class*=select__control],[class*=-control]')) || /react-select/.test(a.id || '')}; })()
"""

KEYS = {"Enter": (13, "\r"), "Escape": (27, ""), "ArrowDown": (40, ""), "ArrowUp": (38, ""), "Tab": (9, ""), "Backspace": (8, "")}


class Tab:
    def __init__(self, browser: Browser, target_id: str, session: str):
        self.b, self.target_id, self.session = browser, target_id, session
        self.next_re = None  # set by the filler from the ATS quirks
        self.review_seen = False  # once a review page shows, Callback never presses Next or Continue here

    def call(self, method: str, params: dict | None = None, timeout: float = 30) -> dict:
        return self.b.call(method, params, self.session, timeout)

    def goto(self, url: str, wait: float = 20) -> None:
        self.call("Page.navigate", {"url": url})
        self.wait_ready(wait)

    def wait_ready(self, wait: float = 20) -> None:
        end = time.monotonic() + wait
        while time.monotonic() < end:
            try:
                if self.eval("document.readyState") == "complete":
                    time.sleep(0.8)
                    return
            except CDPError:
                pass
            time.sleep(0.4)

    def eval(self, expr: str, timeout: float = 30):
        r = self.call("Runtime.evaluate", {"expression": expr, "returnByValue": True, "awaitPromise": True}, timeout)
        if r.get("exceptionDetails"):
            raise CDPError("page script failed: " + str(r["exceptionDetails"].get("text") or r["exceptionDetails"])[:300])
        return (r.get("result") or {}).get("value")

    def url(self) -> str:
        return self.eval("location.href") or ""

    def describe(self, selector: str) -> dict | None:
        return self.eval("{" + FIND_JS + f"(() => {{ const f = __cbFind({json.dumps(selector)}); return f ? __cbDesc(f.els[0], f.D) : null; }})()" + "}")

    def click(self, selector: str) -> str:
        """A real (trusted) mouse click, after the guard has checked what the element is."""
        d = self.describe(selector)
        if not d:
            return "missing"
        guard.check_click(d, self.next_re)
        if not d.get("w") or not d.get("h"):
            return "hidden"
        self.mouse(d["x"], d["y"])
        return "ok"

    def mouse(self, x: float, y: float) -> None:
        # No mouseMoved first: in a tab that is not in front, Chrome keeps that event until the next drawn frame, up to half a minute.
        for t in ("mousePressed", "mouseReleased"):
            self.call("Input.dispatchMouseEvent", {"type": t, "x": x, "y": y, "button": "left", "clickCount": 1})
            time.sleep(0.02)

    def type_text(self, text: str) -> None:
        self.call("Input.insertText", {"text": text})

    def press(self, key: str) -> None:
        guard.check_key(key, self.eval(ACTIVE_JS) or {})
        code, txt = KEYS.get(key, (0, ""))
        for t in ("keyDown", "keyUp"):
            p = {"type": t, "key": key, "code": key, "windowsVirtualKeyCode": code, "nativeVirtualKeyCode": code}
            if t == "keyDown" and txt:
                p["text"] = txt
            self.call("Input.dispatchKeyEvent", p)

    def type_into(self, selector: str, value: str) -> str:
        """Focus the field, select what is in it and type the value like a person (Input.insertText), then read it
        back. React and Vue forms keep typed values that a direct value set can lose."""
        sel = json.dumps(selector)
        ok = self.eval("{" + FIND_JS + f"""(() => {{ const f = __cbFind({sel}); if (!f) return 'missing'; const el = f.els[0];
          el.scrollIntoView({{block: 'center', behavior: 'instant'}}); el.focus();
          if (el.isContentEditable && !('value' in el)) {{ const d = el.ownerDocument, r = d.createRange(); r.selectNodeContents(el);
            const s = d.getSelection(); s.removeAllRanges(); s.addRange(r); }} else if (typeof el.select === 'function') el.select();
          return 'ok'; }})()""" + "}")
        if ok != "ok":
            return ok or "missing"
        if value:
            self.call("Input.insertText", {"text": value})
        got = self.eval("{" + FIND_JS + f"""(() => {{ const f = __cbFind({sel}); if (!f) return null; const el = f.els[0];
          const v = (el.isContentEditable && !('value' in el)) ? el.innerText : el.value;
          el.dispatchEvent(new FocusEvent('focusout', {{bubbles: true}})); el.blur(); return v; }})()""" + "}")
        norm = lambda s: " ".join(str(s or "").split())  # noqa: E731
        if norm(got) == norm(value):
            return "ok"
        dg, dv = "".join(c for c in str(got or "") if c.isdigit()), "".join(c for c in value if c.isdigit())
        if len(dv) >= 7 and len(dg) >= 7 and (dv.endswith(dg) or dg.endswith(dv)):
            return "ok"  # a phone box that reformats or splits off the country code
        return "not kept"

    def set_files(self, selector: str, files: list[str]) -> bool:
        doc = self.call("DOM.getDocument", {"depth": -1, "pierce": True})
        node = self.call("DOM.querySelector", {"nodeId": doc["root"]["nodeId"], "selector": selector}).get("nodeId")
        if not node:
            node = self._find_in_frames(doc["root"], selector)
        if not node:
            return False
        self.call("DOM.setFileInputFiles", {"nodeId": node, "files": files})
        return True

    def _find_in_frames(self, root: dict, selector: str) -> int | None:
        stack = [root]
        while stack:
            n = stack.pop()
            cd = n.get("contentDocument")
            if cd:
                hit = self.call("DOM.querySelector", {"nodeId": cd["nodeId"], "selector": selector}).get("nodeId")
                if hit:
                    return hit
                stack.append(cd)
            stack.extend(n.get("children") or [])
            stack.extend(n.get("shadowRoots") or [])
        return None

    def set_title_prefix(self, prefix: str) -> None:
        self.eval(f"document.title = {json.dumps(prefix)} + ' ' + document.title.replace(/^\\[[^\\]]*\\]\\s*/, '')")

    def close(self) -> None:
        try:
            self.b.call("Target.closeTarget", {"targetId": self.target_id})
        except CDPError:
            pass
