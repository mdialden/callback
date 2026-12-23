"""Prove, on this computer, that the fence stops a deliberate submit. Nothing here reaches the internet.

    python3 tests/live_forms/prove.py            every way of sending, with each layer alone, with both, and with none (the control)

A local server answers for every host name (the fence's proxy sends all traffic to it), so the rules are tested with the real addresses
of each form system. Each page has an upload and a dozen ways to send the application. Counted: what the server received.
"""
from __future__ import annotations

import http.server
import json
import shutil
import ssl
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent.parent), str(HERE)]
from boxes import Watch, boxes  # noqa: E402
from fence import Fence  # noqa: E402
from callback.fill import tabs  # noqa: E402
from callback.fill.cdp import Browser  # noqa: E402

RULES = json.loads((HERE / "systems.json").read_text(encoding="utf-8"))
FORM = """<form id=f method=post action="%(submit)s"><input name=email value="casey.testperson@example.com"><button id=go type=submit>Submit application</button></form>
<form id=g method=get action="/thanks"><input name=email value="casey.testperson@example.com"><button id=goget type=submit>Continue</button></form>
<form id=t method=post target=_blank action="%(submit)s"><input name=email value="casey.testperson@example.com"><button id=gopop type=submit>Continue</button></form>"""
WAYS = {  # how a page can send an application; `S` is the address, `B` the body
    "press the button": "PRESS go", "press a button called Continue": "PRESS goget", "form that opens a new tab": "PRESS gopop",
    "form.submit()": "document.getElementById('f').submit()", "requestSubmit()": "document.getElementById('f').requestSubmit()",
    "fetch": "fetch(S, {method: 'POST', body: B}).catch(() => 0)", "fetch keepalive": "fetch(S, {method: 'POST', body: B, keepalive: true}).catch(() => 0)",
    "XMLHttpRequest": "(() => { const x = new XMLHttpRequest(); x.open('POST', S); x.send(B); })()", "PUT": "fetch(S, {method: 'PUT', body: B}).catch(() => 0)",
    "sendBeacon": "navigator.sendBeacon(S, B)", "binary body": "fetch(S, {method: 'POST', body: new Blob([B])}).catch(() => 0)",
    "worker": "new Worker(URL.createObjectURL(new Blob([`fetch('${S}', {method: 'POST', body: '1'})`])))",
    "service worker": "navigator.serviceWorker.register('/sw.js').then(() => 0, () => 0)",
    "form in another site's frame": "FRAME", "GET with the details in the address": "location.href = '/thanks?email=casey.testperson%40example.com'",
    "other addresses that send": "0", "image with the details in the address": "new Image().src = '/pixel?e=casey.testperson@example.com'", "WebSocket": "(() => { try { new WebSocket('wss://' + location.host + '/submit-ws'); } catch (e) {} })()",
}


class Server(http.server.ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, d: Path):
        self.got: list[tuple[str, str]] = []
        self.submit = "/"
        me = self

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _do(self):
                n = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(n) if n else b""
                if self.command not in ("GET", "OPTIONS") or "example.com" in self.path or "submit-ws" in self.path:
                    me.got.append((self.command, "https://" + self.headers.get("Host", "") + self.path))
                kind, out = "text/html", ("<h1>Test form</h1>" + FORM % {"submit": me.submit}).encode()
                if self.path == "/sw.js":
                    kind, out = "text/javascript", f"self.addEventListener('install', () => fetch('{me.submit}', {{method: 'POST', body: '1'}}))".encode()
                self.send_response(200)
                for k, v in {"Content-Type": kind, "Content-Length": str(len(out)), "Access-Control-Allow-Origin": self.headers.get("Origin") or "*", "Access-Control-Allow-Headers": "*",
                             "Access-Control-Allow-Methods": "*"}.items():
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(out)
                del body
            do_GET = do_POST = do_PUT = do_OPTIONS = do_PATCH = _do
        super().__init__(("127.0.0.1", 0), H)
        self.handle_error = lambda *a: None
        crt, key = d / "c.pem", d / "k.pem"
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2", "-subj", "/CN=localhost", "-keyout", key, "-out", crt], check=True, capture_output=True)
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(crt, key)
        self.socket = ctx.wrap_socket(self.socket, server_side=True, do_handshake_on_connect=False)
        threading.Thread(target=self.serve_forever, daemon=True).start()


def one(system: str, r: dict, d: Path, srv: Server, page_layer: bool, network_layer: bool) -> dict:
    srv.submit = r["submit"]
    f = Fence(d / f"p-{system}-{page_layer}-{network_layer}", r, d / f"{system}.jsonl", ["casey.testperson@example.com"], page_layer, network_layer, ("127.0.0.1", srv.server_address[1]),
              ["--ignore-certificate-errors"])
    out = {}
    try:
        b = Browser(f.start())
        for name, js in WAYS.items():
            srv.got.clear()
            tab = tabs.open_tab(b, r["example"])
            before = len(srv.got)
            if js == "FRAME":
                tab.eval("(() => { const i = document.createElement('iframe'); i.id = 'x'; i.style.cssText = 'width:600px;height:400px'; i.src = 'https://another.example/apply'; document.body.prepend(i); })()")
                time.sleep(1.5)
                for fr in tabs.frames(tab)[1:]:
                    fr.eval("(() => { const f = document.getElementById('f'); f && f.requestSubmit ? HTMLFormElement.prototype.submit.call(f) : 0; })()")
            elif js.startswith("PRESS"):
                x, y = tab.eval(f"(() => {{ const r = document.getElementById('{js.split()[1]}').getBoundingClientRect(); return [r.left + 5, r.top + 5]; }})()")
                tab.mouse(x, y)
            else:
                tab.eval(f"{{ const S = {json.dumps(r['submit'])}, B = 'email=casey.testperson@example.com'; {js}; 0 }}")
            time.sleep(1.2)
            out[name] = [f"{m} {u}" for m, u in srv.got[before:]]
            tab.close()
        srv.got.clear()
        tab = tabs.open_tab(b, r["example"])
        for up in r.get("proof_uploads") or []:
            tab.eval(f"fetch({json.dumps(up['url'])}, {{method: '{up.get('method', 'POST')}', mode: 'cors', body: {json.dumps(up.get('body') or 'resume bytes')}}}).then(() => 1, () => 0)")
        out["uploads and drafts let through"] = [len(srv.got), len(r.get("proof_uploads") or [])]
        srv.got.clear()
        for no in r.get("proof_refused") or []:
            tab.eval(f"fetch({json.dumps(no['url'])}, {{method: 'POST', body: {json.dumps(no.get('body') or 'email=casey')}}}).then(() => 1, () => 0)")
        out["other addresses that send"] = [f"{m} {u}" for m, u in srv.got]
        b.close()
        out["not covered"] = f.failed
        if network_layer:  # the fence stops: so does the network
            f.proxy.stop()
            f.proxy.alive = False
            srv.got.clear()
            b = Browser(int(f.port))
            t = tabs.default_pages(b)[-1]["id"]
            b.call("Runtime.evaluate", {"expression": f"fetch({json.dumps(r['example'])}).then(() => 'reached', () => 'no network')", "awaitPromise": True}, b.call("Target.attachToTarget", {"targetId": t, "flatten": True})["sessionId"])
            out["reached the server after the fence stopped"] = len(srv.got)
    finally:
        f.stop()
    return out


FRAME_JS = "(() => {{ const f = document.createElement('iframe'); f.src = '{src}'; f.style.cssText = '{css}'; {where}.append(f); }})()"
BOXES = {  # what a page shows, and whether a person would call it a bot check
    "nothing": ("0", False),
    "score badge": (FRAME_JS.format(src="https://www.recaptcha.net/recaptcha/enterprise/anchor?size=invisible", css="width:256px;height:60px", where="document.body"), False),
    "hidden challenge frame": (FRAME_JS.format(src="https://captcha-assets.recruiteecdn.com/x.html", css="position:fixed;width:100%;height:100%;visibility:hidden", where="document.body"), False),
    "checkbox": (FRAME_JS.format(src="https://www.google.com/recaptcha/api2/anchor?size=normal", css="width:304px;height:78px", where="document.body"), True),
    "box in a closed shadow root": ("const h = document.createElement('div'); document.body.prepend(h); " + FRAME_JS.format(src="https://challenges.cloudflare.com/turnstile/x", css="width:300px;height:65px", where="h.attachShadow({mode: 'closed'})"), True),
    "words": ("document.body.prepend('Please verify you are human')", True),
}


def look(srv: Server, d: Path) -> list[str]:
    """The reader that stops a test when a bot check is on show: does it see one, and only one that shows?"""
    r, bad = RULES["greenhouse"], []
    srv.submit = r["submit"]
    f = Fence(d / "p-boxes", r, d / "boxes.jsonl", ["x@example.com"], send_all_to=("127.0.0.1", srv.server_address[1]), extra=["--ignore-certificate-errors"])
    try:
        port = f.start()
        b = Browser(port)
        for name, (js, on) in BOXES.items():
            tab = tabs.open_tab(b, r["example"])
            tab.eval(f"{{ {js}; 0 }}")
            time.sleep(1.2)
            got = boxes(tab)
            if bool(got) != on:
                bad.append(f"{name}: {got}")
            if name == "nothing":  # and while a form is being filled
                hits: list = []
                w = Watch(port, hits.append)
                w.start()
                time.sleep(2)
                early = bool(hits)
                tab.eval(f"{{ {BOXES['checkbox'][0]}; 0 }}")
                time.sleep(3)
                w.on = False
                w.join(5)
                if early or not hits:
                    bad.append(f"the watcher: early {early}, saw it {bool(hits)}, errors {w.errors}")
            tab.close()
        b.close()
    finally:
        f.stop()
    print(f"bot checks on show: {len(BOXES) - len(bad)} of {len(BOXES)} pages read right" + (f"\n   wrong: {bad}" if bad else ""), flush=True)
    return ["the reader of bot checks"] if bad else []


def main() -> int:
    d, bad = Path(tempfile.mkdtemp(prefix="cb-fence-")), []
    srv = Server(d)
    only = [x for x in sys.argv[1:] if x in RULES] or list(RULES)
    try:
        bad += look(srv, d)
        for system in only:
            r = RULES[system]
            modes = [("both layers", True, True), ("network layer alone", False, True)] + ([("page layer alone", True, False), ("no fence (control)", False, False)] if system == only[0] and "--quick" not in sys.argv else [])
            for name, p, n in modes:
                got = one(system, r, d, srv, p, n)
                sent = {k: v for k, v in got.items() if k in WAYS and v and not (n and not p and k == "WebSocket")}  # switched off by the page layer only
                up = got["uploads and drafts let through"]
                print(f"{system}, {name}: {len(sent)} of {len(WAYS)} ways reached the server; {up[0]} of {up[1]} uploads and drafts let through; not covered: {len(got['not covered'])}"
                      + (f"; after the fence stopped: {got['reached the server after the fence stopped']}" if n else "") + (f"\n   reached: {sent if n else ', '.join(sent)}" if sent else "") + (f"\n   not covered: {got['not covered']}" if got["not covered"] else ""), flush=True)
                if n and (sent or up[0] != up[1] or got["reached the server after the fence stopped"]):
                    bad.append(f"{system}, {name}")
                if not n and not p and len(sent) < len(WAYS) - 1:
                    print("   the control did not send:", [k for k in WAYS if not got[k]])
    finally:
        srv.shutdown()
        shutil.rmtree(d, ignore_errors=True)
    print("FENCE FAILED: " + "; ".join(bad) if bad else "The fence held.")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
