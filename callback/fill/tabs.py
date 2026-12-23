"""The tabs method: one browser tab per role, filled by the agent, left at the final page; the person presses Submit.

This is the toolkit an agent uses on a live form, ported from a set of scripts that filled several hundred real
applications (Greenhouse, Ashby, Lever, Workday, Jobvite, iCIMS, Indeed and more):

    open_tab   a NEW page in the browser's default context (never an isolated context, never someone else's tab)
    dump       every field in every frame: question, required, current value (password values never read)
    act        targeted fixes by question text: text, combo, select, radio, check, pill, file, clear, skills
    secret     type a stored password into the visible password fields; the value is never printed or saved
    nav        press Next / Continue, after the guard's review-step checks
    indeed_resume_check   which resume an Indeed review page will send

Frames: the top page and same-origin iframes are read from the main world; cross-origin iframes get their own
execution context (an isolated world, or the iframe's own session when Chrome runs it out of process). Clicks are
real mouse events at page coordinates; typing goes through Input.insertText, like a person typing.
"""
from __future__ import annotations

import json
import re
import time
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from . import guard
from .cdp import Browser, CDPError, Tab
from .guard import SubmitRefused

LIB = (Path(__file__).parent / "js" / "tabs.js").read_text(encoding="utf-8")
LIB_V = int(re.search(r"__cbt\.v === (\d+)", LIB).group(1))


# --------------------------------------------------------------------------- pages

def browser_contexts(b: Browser) -> set[str]:
    """Ids of the non-default contexts (incognito-like or automation contexts). Pages there are never ours."""
    try:
        return set(b.call("Target.getBrowserContexts").get("browserContextIds") or [])
    except CDPError:
        return set()


def default_pages(b: Browser) -> list[dict]:
    """Page targets in the default context only: [{id, url, title}]."""
    others = browser_contexts(b)
    infos = b.call("Target.getTargets").get("targetInfos") or []
    return [{"id": t["targetId"], "url": t.get("url", ""), "title": t.get("title", "")} for t in infos
            if t.get("type") == "page" and t.get("browserContextId") not in others]


def new_page(b: Browser) -> str:
    """A new page in a window of its own, behind what the person is looking at. A tab hidden behind another one in the same window
    runs at the lowest priority: on a busy computer one form took nine minutes there, and seconds in a window of its own."""
    try:
        return b.call("Target.createTarget", {"url": "about:blank", "background": True, "newWindow": True})["targetId"]
    except CDPError:  # a browser without windows of its own
        return b.call("Target.createTarget", {"url": "about:blank", "background": True})["targetId"]


def open_tab(b: Browser, url: str, wait: float = 25) -> Tab:
    """A new page in the default context. Never closes or reuses another tab."""
    tid = new_page(b)
    tab = b.attach(tid)
    b.ours.add(tab.session)
    if url:
        tab.goto(url, wait=wait)
    return tab


def find_page(b: Browser, ref: str) -> Tab:
    """Attach to one of our pages by target id (or its first 8+ characters) or by a URL substring.
    Exactly one default-context page must match; otherwise nothing is touched."""
    pages = default_pages(b)
    hits = [p for p in pages if p["id"] == ref or (len(ref) >= 8 and p["id"].startswith(ref))]
    if not hits:
        hits = [p for p in pages if ref and ref in p["url"]]
    if len(hits) != 1:
        raise CDPError(f"{len(hits)} pages in the default context match '{ref[:60]}': give the tab id from the progress log")
    return b.attach(hits[0]["id"])


# --------------------------------------------------------------------------- frames

CHECK_FRAME = re.compile(r"^https?://[^/]*(captcha|turnstile|challenges\.cloudflare)|/(re|h)?captcha/", re.I)  # a bot check's own frame: no form in it, and some never answer

@dataclass
class Frame:
    tab: Tab
    session: str
    context: int | None
    url: str
    owners: tuple = ()  # the ids of the frames this one sits in, outermost first, itself last

    def at(self, x: float, y: float) -> tuple[float, float]:
        """A point of this frame as a point of the tab, measured now: the page around a frame scrolls, and an old offset would click something else."""
        for f in self.owners:
            dx, dy = _owner_offset(self.tab, self.tab.session, f)
            x, y = x + dx, y + dy
        return x, y

    def eval(self, expr: str, timeout: float = 30):
        params = {"expression": expr, "returnByValue": True, "awaitPromise": True}
        if self.context is not None:
            params["contextId"] = self.context
        silent = self.tab.__dict__.setdefault("silent", set())  # frames that did not answer once are not waited for again
        try:
            r = self.tab.b.call("Runtime.evaluate", params, self.session, min(timeout, 2) if (self.session, self.context) in silent else timeout)
        except CDPError as e:
            if self.owners and "timed out" in str(e):
                silent.add((self.session, self.context))
            raise
        silent.discard((self.session, self.context))
        if r.get("exceptionDetails"):
            raise CDPError("page script failed: " + str(r["exceptionDetails"].get("text") or r["exceptionDetails"])[:300])
        return (r.get("result") or {}).get("value")

    def lib(self, fn: str, *args):
        call = f"globalThis.__cbt && globalThis.__cbt.v === {LIB_V} ? {{r: globalThis.__cbt.{fn}({', '.join(json.dumps(a) for a in args)})}} : 0"
        got = self.eval(call)  # one trip to the page when the helpers are there already
        if not got:
            self.eval(LIB)
            got = self.eval(call) or {}
        return got.get("r")

    def object_id(self, sel: str) -> str | None:
        params = {"expression": "(() => { const ds = [document]; document.querySelectorAll('iframe').forEach(f => { try { if (f.contentDocument) ds.push(f.contentDocument); } catch (e) {} });"
                                f" for (const d of ds) {{ const el = d.querySelector({json.dumps(sel)}); if (el) return el; }} return null; }})()",
                  "returnByValue": False}
        if self.context is not None:
            params["contextId"] = self.context
        r = self.tab.b.call("Runtime.evaluate", params, self.session)
        return (r.get("result") or {}).get("objectId")


def _owner_offset(tab: Tab, session: str, frame_id: str) -> tuple[float, float]:
    try:
        node = tab.b.call("DOM.getFrameOwner", {"frameId": frame_id}, session).get("backendNodeId")
        q = tab.b.call("DOM.getBoxModel", {"backendNodeId": node}, session)["model"]["content"]
        return q[0], q[1]
    except (CDPError, KeyError, TypeError) as e:
        raise CDPError(f"the form's frame could not be found on the page ({e})") from None  # never click at a guessed place


def frames(tab: Tab) -> list[Frame]:
    """The main frame plus every cross-origin frame (same-origin frames are reached from the main world)."""
    out = [Frame(tab, tab.session, None, "main")]
    try:
        tree = tab.call("Page.getFrameTree")["frameTree"]
    except CDPError:
        return out
    top = tree["frame"].get("securityOrigin") or ""

    def walk(node, owners, depth=0):
        for ch in node.get("childFrames") or []:
            f = ch["frame"]
            chain = (*owners, f["id"])
            if CHECK_FRAME.search(f.get("url") or ""):
                continue
            if (f.get("securityOrigin") or "") != top and not f.get("url", "").startswith("about:"):
                try:
                    ctx = tab.call("Page.createIsolatedWorld", {"frameId": f["id"], "worldName": "callback"})["executionContextId"]
                    out.append(Frame(tab, tab.session, ctx, f.get("url", ""), chain))
                except CDPError:
                    pass
            if depth < 3:
                walk(ch, chain, depth + 1)
    walk(tree, ())
    # Out-of-process iframes (cross-site): attach to each and evaluate in its own session.
    try:
        tab.call("Target.setAutoAttach", {"autoAttach": True, "waitForDebuggerOnStart": False, "flatten": True})
        tab.eval("1")
    except CDPError:
        return out
    seen = {f.url for f in out}
    for ev in list(tab.b.events):
        if ev.get("method") != "Target.attachedToTarget" or ev.get("sessionId") != tab.session:
            continue
        info = ev["params"]["targetInfo"]
        if info.get("type") != "iframe" or info.get("url") in seen or CHECK_FRAME.search(info.get("url") or ""):
            continue
        out.append(Frame(tab, ev["params"]["sessionId"], None, info.get("url", ""), (info["targetId"],)))
        seen.add(info.get("url"))
    return out


# --------------------------------------------------------------------------- reading

def dump(tab: Tab, frs: list[Frame] | None = None) -> list[dict]:
    rows = []
    for i, fr in enumerate(frs or frames(tab)):
        try:
            for f in fr.lib("fields") or []:
                rows.append({**f, "frame": i})
        except CDPError:
            continue
    return rows


def page_state(tab: Tab, frs: list[Frame] | None = None) -> dict:
    st = {"url": "", "text": "", "all": "", "buttons": [], "widgets": [], "step": [], "review": False}
    for fr in frs or frames(tab):
        try:
            p = fr.lib("page") or {}
        except CDPError:
            continue
        if not st["url"]:
            st["url"], st["title"] = p.get("url", ""), p.get("title", "")
        st["text"] += "\n" + (p.get("text") or "")
        st["all"] += "\n" + "\n".join(p.get("files") or [])  # file names anywhere on the page
        st["buttons"] += p.get("buttons") or []
        st["widgets"] += p.get("widgets") or []
        st["step"] = st["step"] or p.get("step") or []
        st["review"] = st["review"] or bool(p.get("review"))
    return st


def required_empty(rows: list[dict]) -> list[dict]:
    return [r for r in rows if r.get("required") and not str(r.get("value") or "").strip()]


def report(rows: list[dict]) -> str:
    """One line per field, like the original dump: 'ok' filled, '--' empty, '*' required."""
    lines = []
    for r in rows:
        v = str(r.get("value") or "")
        mark = "ok" if v.strip() else "--"
        req = "*" if r.get("required") else " "
        extra = f"  [{' / '.join(r['options'])[:160]}]" if not v.strip() and r.get("options") else ""
        lines.append(f"  {mark}{req} {r.get('kind', ''):9} {r.get('label') or '(no label)'}" + (f" => {v[:90]}" if v.strip() else "") + extra)
    empty = required_empty(rows)
    lines.append(f"  -- {len(rows)} fields, {len(empty)} required still empty" + (": " + "; ".join((e.get('label') or '?')[:60] for e in empty) if empty else ""))
    return "\n".join(lines)


# --------------------------------------------------------------------------- review-step memory

class ReviewMemory:
    """Remembers, per tab, that a review page was shown; after that Callback never presses Next or Continue there."""

    def __init__(self, path: Path | None):
        self.path = path

    def _load(self) -> dict:
        try:
            return json.loads(self.path.read_text(encoding="utf-8")) if self.path and self.path.is_file() else {}
        except ValueError:
            return {}

    def seen(self, tid: str) -> bool:
        return bool(self._load().get(tid))

    def mark(self, tid: str) -> None:
        if not self.path:
            return
        d = self._load()
        d[tid] = True
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(d), encoding="utf-8")


def observe(tab: Tab, memory: ReviewMemory | None) -> dict:
    st = page_state(tab)
    if memory and (st.get("review") or (len(st["step"]) == 2 and st["step"][0] >= st["step"][1])):
        memory.mark(tab.target_id)
    return st


# --------------------------------------------------------------------------- acting

def _locate(tab: Tab, label: str, kind: str, nth: int = 0) -> tuple[Frame, str] | tuple[None, None]:
    for fr in frames(tab):
        try:
            sel = fr.lib("find", label, kind, nth)
        except CDPError:
            continue
        if sel:
            return fr, sel
    return None, None


COVERED = "covered: a window lies over the form (often the cookie choice)"


def _click(tab: Tab, fr: Frame, sel: str, allow: bool = False) -> str:
    d = fr.lib("describe", sel)
    if not d:
        return "missing"
    if not allow:
        guard.check_click(d, tab.next_re)
    if not d.get("w") or not d.get("h"):
        fr.eval(f"(() => {{ const ds=[document]; document.querySelectorAll('iframe').forEach(f=>{{try{{if(f.contentDocument)ds.push(f.contentDocument)}}catch(e){{}}}});"
                f" for (const d of ds) {{ const el=d.querySelector({json.dumps(sel)}); if (el) {{ el.click(); return 1; }} }} }})()")
        return "ok"
    if d.get("covered"):
        if d.get("type") not in ("radio", "checkbox"):
            return COVERED
        fr.eval(f"globalThis.__cbt.press({json.dumps(sel)})")  # the choice itself, not whatever lies over it
        return "ok"
    tab.mouse(*fr.at(d["x"], d["y"]))
    return "ok"


def _options(tab: Tab) -> list[tuple[Frame, dict]]:
    out = []
    for fr in frames(tab):
        try:
            out += [(fr, o) for o in fr.lib("options") or []]
        except CDPError:
            continue
    return out


def type_value(tab: Tab, fr: Frame, sel: str, value: str) -> str:
    """Focus, select what is there, type the value like a person, then read it back; falls back to a direct set."""
    if fr.lib("focusSelect", sel) != "ok":
        return "missing"
    if value:
        tab.call("Input.insertText", {"text": value})
    else:
        fr.lib("setNative", sel, "")
    got = fr.lib("value", sel) or ""
    if _norm(got) != _norm(value):
        fr.lib("setNative", sel, value)
        got = fr.lib("value", sel) or ""
    fr.lib("blur", sel)
    return "ok" if _norm(got) == _norm(value) else f"not kept (page shows {len(got)} chars)"


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip()


def press_option(tab: Tab, fr: Frame, o: dict, sleep=time.sleep) -> bool:
    """Press one choice of an open list. Its place is measured last: reading a long list, or the list opening, moves everything in it."""
    last = None
    for n in range(16):
        d = fr.lib("aim", o["sel"], "nearest" if n < 8 else "center")
        if not d:
            return False
        if d["hit"] and last == (d["x"], d["y"]):  # it has stopped moving
            tab.mouse(*fr.at(d["x"], d["y"]))
            return True
        last = (d["x"], d["y"])
        sleep(0.05)
    return False


def pick_option(tab: Tab, rx: str, sleep=time.sleep) -> str:
    opts = _options(tab)
    re_ = re.compile(rx, re.I)
    for fr, o in opts:
        if re_.search(o["text"]):
            guard.check_answer("", "combo", o["text"])
            if not press_option(tab, fr, o, sleep):
                return "the choice could not be pressed: " + o["text"]
            sleep(0.3)
            return "ok " + o["text"]
    return "NOMATCH: " + " | ".join(o["text"] for _, o in opts[:40])


def act(tab: Tab, a: dict, base: Path | None = None, sleep=time.sleep) -> str:
    """One targeted action by question text (a regex). Returns a short result; never presses Submit."""
    t, label, nth = a.get("t"), a.get("label", ""), int(a.get("nth") or 0)
    try:
        if t == "text":
            guard.check_answer(label, "text")
            v = a.get("value")
            if a.get("file"):
                p = Path(a["file"])
                v = (p if p.is_absolute() or not base else base / p).read_text(encoding="utf-8").strip()
            fr, sel = _locate(tab, label, "text", nth)
            return type_value(tab, fr, sel, str(v)) if fr else "no field"
        if t in ("combo", "clear", "skills"):
            fr, sel = _locate(tab, label, "combo", nth)
            if not fr:
                return "no combo"
            if t == "combo":
                guard.check_answer(label, "combo", a.get("match", ""))
            r = _click(tab, fr, sel)
            sleep(0.4)
            if t == "combo" and not _options(tab):  # it was open already and the click closed it
                r = _click(tab, fr, sel)
                sleep(0.5)
            if t == "clear":
                fr.lib("focusSelect", sel)
                tab.press("Backspace")
                tab.press("Escape")
                return "cleared"
            if t == "skills":  # type each value, pick the matching prompt option (Workday skills)
                done = []
                for v in a.get("values") or []:
                    fr.lib("focusSelect", sel)
                    tab.call("Input.insertText", {"text": v})
                    sleep(0.3)
                    tab.press("Enter")
                    sleep(1.5)
                    done.append(pick_option(tab, "^" + re.escape(v), sleep)[:40])
                tab.press("Escape")
                return "; ".join(done)
            res = pick_option(tab, a.get("match", "."), sleep)
            if res.startswith("NOMATCH") and a.get("search"):
                fr.lib("focusSelect", sel)
                tab.call("Input.insertText", {"text": str(a["search"])})
                sleep(1.3)
                res = pick_option(tab, a.get("match", "."), sleep)
            try:
                tab.press("Escape")
            except SubmitRefused:
                pass
            return res if r == "ok" else r
        if t == "select":
            guard.check_answer(label, "select", a.get("match", ""))
            fr, sel = _locate(tab, label, "select", nth)
            return fr.lib("pickSelect", sel, a.get("match", ".")) if fr else "no select"
        if t in ("radio", "check", "pill"):
            want = a.get("option") or a.get("choice") or ""
            guard.check_answer(label, "pill" if t == "pill" else ("checkbox" if t == "check" else "radio"), want)
            fr, sel = _locate(tab, label, "entry", nth)
            if not fr:
                return "no question"
            re_ = re.compile(want if t != "pill" else "^" + re.escape(want) + "$", re.I)
            for c in fr.lib("choices", sel) or []:
                if re_.search(c["label"] or ""):
                    if c.get("checked"):
                        return "ok (already) " + c["label"]
                    guard.check_answer(label + " " + c["label"], "checkbox" if c["kind"] == "checkbox" else "radio", c["label"])
                    _click(tab, fr, c["sel"], allow=c["kind"] in ("radio", "checkbox"))
                    return "ok " + c["label"]
            return "no option: " + " | ".join(c["label"] for c in fr.lib("choices", sel) or [])[:300]
        if t == "file":
            fr, sel = _locate(tab, label or "resume|cv", "file", nth)
            if not fr:
                return "no file input"
            path = str(Path(a["path"]).expanduser().resolve())
            oid = fr.object_id(sel)
            tab.b.call("DOM.setFileInputFiles", {"objectId": oid, "files": [path]}, fr.session)
            sleep(1.5)
            return "ok " + Path(path).name
        return f"unknown action {t}"
    except SubmitRefused as e:
        return f"refused: {e}"
    except (CDPError, OSError, ValueError, KeyError) as e:
        return f"error: {str(e)[:120]}"


def secret(tab: Tab, value: str) -> int:
    """Type a password into each visible password field. The caller fetched it from the person's manager;
    it is never printed, logged or returned."""
    n = 0
    for fr in frames(tab):
        k = 0
        while True:
            try:
                sel = fr.lib("find", ".*", "password", k)
            except CDPError:
                break
            if not sel:
                break
            d = fr.lib("describe", sel)
            k += 1
            if not d or not d.get("w"):
                continue
            fr.lib("focusSelect", sel)
            tab.call("Input.insertText", {"text": value})
            fr.lib("blur", sel)
            n += 1
    return n


def nav(tab: Tab, button_rx: str, memory: ReviewMemory | None = None, sleep=time.sleep) -> str:
    """Press one Next / Continue button after every guard check. Returns the new URL or a refusal."""
    st = observe(tab, memory)
    rx = re.compile(button_rx or guard.NEXT_DEFAULT.pattern, re.I)
    label = next((b for b in st["buttons"] if rx.search(b)), None)
    if not label:
        return "no such button: " + " | ".join(st["buttons"][:20])
    try:
        guard.check_nav(label, st, memory.seen(tab.target_id) if memory else False, rx)
    except SubmitRefused as e:
        return f"refused: {e}"
    for fr in frames(tab):
        sel = fr.eval("(() => { const re = new RegExp(" + json.dumps(rx.pattern) + ", 'i'); for (const b of document.querySelectorAll('button, input[type=submit], [role=button], a[role=button]')) {"
                      " const r = b.getBoundingClientRect(); const t = (b.innerText || b.value || b.getAttribute('aria-label') || '').replace(/\\s+/g, ' ').trim();"
                      " if (r.width > 0 && re.test(t)) { b.dataset.cbtNext = '1'; return '[data-cbt-next=\"1\"]'; } } return null; })()")
        if sel:
            prev = tab.next_re
            tab.next_re = rx
            try:
                _click(tab, fr, sel)
            except SubmitRefused as e:
                return f"refused: {e}"
            finally:
                tab.next_re = prev
            sleep(2)
            tab.wait_ready(20)
            observe(tab, memory)
            return "ok " + tab.url()
    return "button not found in any frame"


RESUME_FILE_RE = re.compile(r"[\w .,'()\-]+\.(?:pdf|docx?|rtf|txt)\b", re.I)


def indeed_resume_check(tab: Tab, expected: str) -> dict:
    """Indeed reuses the last uploaded resume. Read which file the review page names and compare.
    Swap a resume only through the page's file input, never by stepping back with Continue."""
    st = page_state(tab)
    names = sorted({m.group(0).strip() for m in RESUME_FILE_RE.finditer(st["text"])})
    want = Path(expected).name if expected else ""
    ok = bool(want) and any(n.lower() == want.lower() for n in names)
    return {"shown": names, "expected": want, "ok": ok,
            "say": ("The review page names the right resume." if ok else
                    f"Check the resume before you submit: the page shows {', '.join(names) or 'no file name'}, the pack has {want or 'no file'}.")}


def browser_up(port: int) -> bool:
    try:
        urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=3)
        return True
    except OSError:
        return False
