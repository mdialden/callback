"""A small Chrome DevTools Protocol client over a stdlib WebSocket. Enough to open tabs, run page
scripts, set file inputs and read results. No third-party packages.
"""
from __future__ import annotations

import base64
import json
import os
import socket
import struct
import time
import urllib.request
from urllib.parse import urlparse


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

    def _read(self, n: int) -> bytes:
        while len(self.buf) < n:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise CDPError("websocket closed")
            self.buf += chunk
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def recv(self) -> str:
        parts = []
        while True:
            b1, b2 = self._read(2)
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


class Browser:
    """Connected to one Chrome on a debugging port. Each Tab is a page target."""

    def __init__(self, port: int, host: str = "127.0.0.1"):
        self.base = f"http://{host}:{port}"
        info = json.load(urllib.request.urlopen(self.base + "/json/version", timeout=5))
        self.ws = WebSocket(info["webSocketDebuggerUrl"])
        self.mid = 0

    def call(self, method: str, params: dict | None = None, session: str | None = None, timeout: float = 30) -> dict:
        self.mid += 1
        msg = {"id": self.mid, "method": method, "params": params or {}}
        if session:
            msg["sessionId"] = session
        self.ws.send(json.dumps(msg))
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            data = json.loads(self.ws.recv())
            if data.get("id") == self.mid:
                if "error" in data:
                    raise CDPError(f"{method}: {data['error'].get('message')}")
                return data.get("result", {})
        raise CDPError(f"{method}: timed out")

    def new_tab(self, url: str = "about:blank") -> "Tab":
        tid = self.call("Target.createTarget", {"url": url})["targetId"]
        sid = self.call("Target.attachToTarget", {"targetId": tid, "flatten": True})["sessionId"]
        t = Tab(self, tid, sid)
        t.call("Page.enable")
        t.call("Runtime.enable")
        return t

    def close(self):
        self.ws.close()


class Tab:
    def __init__(self, browser: Browser, target_id: str, session: str):
        self.b, self.target_id, self.session = browser, target_id, session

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

    def set_files(self, selector: str, files: list[str]) -> bool:
        doc = self.call("DOM.getDocument", {"depth": -1, "pierce": True})
        node = self.call("DOM.querySelector", {"nodeId": doc["root"]["nodeId"], "selector": selector}).get("nodeId")
        if not node:
            return False
        self.call("DOM.setFileInputFiles", {"nodeId": node, "files": files})
        return True

    def set_title_prefix(self, prefix: str) -> None:
        self.eval(f"document.title = {json.dumps(prefix)} + ' ' + document.title.replace(/^\\[[^\\]]*\\]\\s*/, '')")
