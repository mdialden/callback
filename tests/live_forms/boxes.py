"""Is there a visible bot check on an open page? Read only: nothing is pressed, focused, scrolled or changed.

A test on a real form stops at once when there is one, before the first field and at every moment of the filling (run.py watches).
Passive scripts are not a check: a score badge, or a frame with no size. Frames in closed shadow roots are seen too (Turnstile).
"""
from __future__ import annotations

import re
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))
from callback.fill import tabs  # noqa: E402
from callback.fill.cdp import Browser, CDPError  # noqa: E402

FRAME = re.compile(r"captcha|challenges\.cloudflare\.com|arkoselabs|funcaptcha|geetest|perimeterx|awswaf", re.I)
HOLDER = re.compile(r"(^|\s)(g-recaptcha|h-captcha|cf-turnstile|frc-captcha|mtcaptcha|px-captcha)(\s|$)")
TEXT = r"""(() => { const m = (document.body ? document.body.innerText : '').match(/i['’]?m not a robot|i am (not a robot|human)|verify (that )?you are (a )?human|press (and|&) hold|select all (images|squares)|(enter|type) the (characters|text|code) (you see|shown|in the (image|picture))|complete the security check/i); return m && m[0]; })()"""
SEEN = """function () { const r = this.getBoundingClientRect(); return [r.width, r.height, this.checkVisibility ? this.checkVisibility({opacityProperty: true, visibilityProperty: true}) : true]; }"""


def boxes(tab) -> list[str]:
    """What a person would see as a bot check on this page, or []."""
    out, stack = [], [tab.call("DOM.getDocument", {"depth": -1, "pierce": True})["root"]]
    while stack:
        n = stack.pop()
        stack += (n.get("children") or []) + (n.get("shadowRoots") or []) + ([n["contentDocument"]] if n.get("contentDocument") else [])
        a = n.get("attributes") or []
        a = dict(zip(a[::2], a[1::2]))
        frame = n.get("nodeName") == "IFRAME" and FRAME.search(f"{a.get('src', '')} {a.get('title', '')}")
        holder = HOLDER.search(a.get("class", ""))
        if not frame and not holder or re.search(r"[?&]size=invisible", a.get("src", "")) or a.get("data-size") == "invisible":
            continue
        try:
            o = tab.call("DOM.resolveNode", {"backendNodeId": n["backendNodeId"]})["object"]["objectId"]
            w, h, seen = tab.call("Runtime.callFunctionOn", {"objectId": o, "functionDeclaration": SEEN, "returnByValue": True})["result"]["value"]
        except (CDPError, KeyError):  # gone again
            continue
        if seen and w >= 60 and h >= 40:
            out.append(f"{'frame ' + a.get('src', '')[:90] if frame else 'box ' + a.get('class', '')[:60]} {round(w)}x{round(h)}")
    for fr in tabs.frames(tab)[:1] if out else tabs.frames(tab):
        try:
            t = fr.eval(TEXT, 3)  # a check's own frame may not answer at all
        except CDPError:
            continue
        if t:
            out.append(f"text \"{t}\"")
    return out


class Watch(threading.Thread):
    """Looks at every page of the test browser about twice a second; the first visible check calls `stop`."""

    def __init__(self, port: int, stop):
        super().__init__(daemon=True)
        self.port, self.stop_all, self.found, self.looks, self.on, self.errors = port, stop, [], 0, True, 0

    def run(self):
        b = None
        have: dict = {}
        while self.on and not self.found:
            try:
                b = b or Browser(self.port)
                for t in tabs.default_pages(b):
                    if not t["url"].startswith("http"):
                        continue
                    if t["id"] not in have:
                        sid = b.call("Target.attachToTarget", {"targetId": t["id"], "flatten": True})["sessionId"]
                        have[t["id"]] = tabs.Tab(b, t["id"], sid)
                        have[t["id"]].call("Page.enable"), have[t["id"]].call("Runtime.enable")
                    self.found = boxes(have[t["id"]])
                    self.looks += 1
                    if self.found:
                        self.stop_all(self.found)
                        break
            except (CDPError, OSError, KeyError):  # a page that is loading or closing
                self.errors += 1
                have.clear()
                b = None
            time.sleep(0.4)
        b and b.close()
