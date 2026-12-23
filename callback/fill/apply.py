"""`callback apply`: picked roles in, filled forms out. The person presses Submit.

    callback apply 12 14 15            these roles, from the documents to the filled form
    callback apply --top 5             the five best picked roles that have not gone out
    callback apply                     carry on: unfinished roles, and roles that waited for a free tab
    callback apply --answers '{...}'   answers to the questions it asked; saves them for next time and finishes the forms
    callback apply --submitted [ids]   the person pressed Submit: read the proof from the page, mark the role, open the next
    callback apply --watch             stay with the person: notice each sent form, mark it, prepare the next one
    callback apply --practice          fill a made-up form on this computer and read it back
    callback apply --sign-in <role or address>   open a site for the person to sign in to

For each role: is the posting open, are the resume and letter made and checked, which way does this employer take applications,
fill the form, attach the files, read every field back. The result is one of three:

    Just Submit   every question has an answer; only the person's own clicks are left
    Needs you     a question that is not in the record, or a step only the person can do
    Blocked       the posting is closed, or the site will not let a browser in

State is one file, me/apply/state.json, written after every step, so a crash, a closed laptop or a stopped command loses at most the
form in hand; the next run looks at the open tab and carries on. A role that was sent is never filled again.
"""
from __future__ import annotations

import argparse
import base64
import contextlib
import hashlib
import json
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

from .. import answers as bank
from .. import paths
from . import accounts, engine, forms, guard, live, page, quirks, recover, systems, tabs, workday
from .cdp import Browser, CDPError

JUST, NEEDS, BLOCKED, WAITING, SENT_V = "Just Submit", "Needs you", "Blocked", "Waiting", "Sent"
PICKED = ("shortlisted", "found", "packed", "ready", "filled", "needs_you")
OVER = ("closed", "skipped", "withdrawn")
CLOSED_RE = re.compile(r"no longer (accepting|available|open|active)|position (has been|is) (filled|closed)|(job|posting|role|vacancy|position|requisition) (has |is |was )?(been )?(now )?"
                       r"(closed|expired|removed|filled|not found)|applications? (are|is) (now )?closed|not accepting applications", re.I)
CONFIRM_RE = re.compile(r"[^.!?\n]*\b(thank(s| you)( very much)? for (applying|your application|submitting)|application (has been |was |is )?(successfully )?(received|submitted|sent|complete)|"
                        r"(we('ve| have)|we) (successfully )?received your application|successfully (submitted|applied)|you('ve| have) (successfully )?applied)\b[^.!?\n]*", re.I)
NOT_SENT_RE = re.compile(r"\b(not|n't|error|fail\w*|unable|before|once|when|after|if|until|will be|draft|incomplete|save)\b", re.I)


# ------------------------------------------------------------------ state

class State:
    """me/apply/state.json. Written in one go after every change."""

    def __init__(self, me_dir: Path):
        self.path = Path(me_dir) / "apply" / "state.json"
        try:
            self.data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.data = {}
        self.roles: dict[str, dict] = self.data.setdefault("roles", {})

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.data["at"] = datetime.now().isoformat(timespec="seconds")
        paths.write_whole(self.path, json.dumps(self.data, indent=1, ensure_ascii=False, default=str))

    def set(self, rid: str, **kw) -> dict:
        r = self.roles.setdefault(str(rid), {"id": str(rid)})
        r.update(kw)
        self.save()
        return r


class Busy(Exception):
    pass


@contextlib.contextmanager
def one_at_a_time(me_dir: Path):
    """Two runs at once would open the same role twice. The lock goes away with the process, also when it is killed."""
    p = Path(me_dir) / "apply" / "lock"
    p.parent.mkdir(parents=True, exist_ok=True)
    f = p.open("a+")
    try:
        try:
            if os.name == "nt":
                import msvcrt
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise Busy("another `callback apply` is running: wait for it, or stop it first") from None
        yield
    finally:
        f.close()


# ------------------------------------------------------------------ documents

def _digest(me_dir: Path) -> str:
    h = hashlib.sha1()
    for n in ("record.md", "facts.yaml"):
        p = Path(me_dir) / n
        h.update(p.read_bytes() if p.is_file() else b"")
    return h.hexdigest()[:12]


def pack_ready(pk: Path, row: dict, stamp: str) -> bool:
    """A finished, checked pack that still matches the record. A letter the person edited is never made again."""
    try:
        meta = json.loads((pk / "pack.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    resume = pk / (row.get("resume_file") or (meta.get("files") or {}).get("resume") or "resume.pdf")
    if not meta.get("ready") or not resume.is_file():
        return False
    made = pk / "made-from"
    if made.is_file() and made.read_text(encoding="utf-8").strip() != stamp:
        cover = pk / "cover.md"
        return cover.is_file() and cover.stat().st_mtime > made.stat().st_mtime + 5
    return True


def _around(text: str, m) -> str:
    """The matched words with whole words around them."""
    a, b = max(0, m.start() - 40), min(len(text), m.end() + 20)
    while a and not text[a - 1].isspace():
        a -= 1
    while b < len(text) and not text[b].isspace():
        b += 1
    return " ".join(text[a:b].split())


def posting_closed(row: dict, me_dir: Path) -> str:
    """'' or why the posting is over, from one plain read of its page. A page that cannot be read says nothing."""
    from .. import http
    url = str(row.get("url") or row.get("apply_route") or "")
    if not url.startswith("http"):
        return ""
    try:
        r = http.for_person(me_dir).get(url)
        if r.status in (404, 410):
            return f"the posting is gone (the site answers {r.status})"
        text = re.sub(r"<(script|style)\b.*?</\1>|<[^>]+>", " ", r.text or "", flags=re.S | re.I)
        m = CLOSED_RE.search(text[:6000])
        return f"the posting is closed: \"{_around(text, m)}\"" if m else ""
    except Exception:  # noqa: BLE001  (offline or a site that refuses plain reads: the tab will tell)
        return ""


def make_documents(row: dict, prof, me_dir: Path, stamp: str) -> dict:
    """Off the main thread: check the posting, make and check the resume and letter. Touches only this role's folder."""
    rid, pk = str(row["id"]), Path(me_dir) / "packs" / str(row["id"])
    try:
        closed = posting_closed(row, me_dir)
        if closed:
            return {"closed": closed}
        if pack_ready(pk, row, stamp):
            return {"ok": True, "made": False}
        from .. import build, cli
        job = cli._find_job(rid) or {**row, "description": ""}
        job["description"] = job.get("description") or cli._fetch_posting(job)
        if not job["description"]:
            return {"why": "the posting text could not be read: paste it into a file, then `callback tailor " + rid + " --posting <file>`"}
        kw = list((prof.pack().get("keyword_weights") or {}).keys())
        res = build.tailor(prof, job, pk, pack_keywords=kw)
        (pk / "made-from").write_text(stamp, encoding="utf-8")
        ks = res.get("keywords") if isinstance(res.get("keywords"), dict) else {}
        track = {"status": "ready" if res["ready"] else "packed", "ats_score": res.get("ats_score") or "", "resume_file": res["files"].get("resume", ""),
                 "cover_file": res["files"].get("cover", ""), "keyword_coverage": ks.get("coverage", "")}
        if not res["ready"]:
            return {"why": f"the resume or letter did not pass its check: see me/packs/{rid}/claims.md and ats.txt, fix it, then `callback tailor {rid}`", "track": track}
        return {"ok": True, "made": True, "track": track, "description": job["description"]}
    except Exception as e:  # noqa: BLE001
        return {"why": f"the documents could not be made ({type(e).__name__}: {str(e)[:120]})"}


# ------------------------------------------------------------------ one tab

def confirmation(tab) -> dict | None:
    """Proof on the page that the application went through: the site's own sentence, on a page that no longer holds the form."""
    st = tabs.page_state(tab)
    rows = [r for r in tabs.dump(tab) if r.get("kind") not in ("search",)]
    if len(rows) > 2 or any(r.get("kind") == "file" for r in rows) or any(re.match(r"\s*(submit|send)\b.*\bapplication|^submit$", b, re.I) for b in st["buttons"]):
        return None
    for m in CONFIRM_RE.finditer(st["text"][:3000]):
        if m.string[m.end():m.end() + 1] == "?":
            continue
        s = " ".join(m.group(0).split())
        if not NOT_SENT_RE.search(m.string[m.start(): m.end(1)]) and not re.search(r"\b(not|n't) (yet )?(complete|finished|submitted)\b", s, re.I):  # "we will write if ..." after the thanks is fine
            return {"sentence": s[:200], "title": st.get("title") or "", "url": st.get("url") or "", "at": datetime.now().isoformat(timespec="seconds")}
    return None


def shot(tab, path: Path) -> str:
    try:
        d = tab.call("Page.captureScreenshot", {"format": "jpeg", "quality": 55, "captureBeyondViewport": True}, 20)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(base64.b64decode(d["data"]))
        return str(path)
    except Exception:  # noqa: BLE001  (a picture is extra)
        return ""


def _files(pk: Path, row: dict) -> dict:
    from .cli import _files as f
    return {k: v for k, v in f(pk, row).items() if Path(v).is_file()}


def look(tab, q: dict) -> tuple[str, str, str] | None:
    """What stops the filler on this page before any field, or None. Reads every frame."""
    pg = engine.read(tab)
    rows = tabs.dump(tab)
    if len(rows) > len(pg.get("fields") or []):
        pg = {**pg, "fields": rows}
    text = str(pg.get("text") or "")
    m = CLOSED_RE.search(text[:3000])
    if m and len(rows) < 3:
        return "Blocked", f"the posting is closed: \"{_around(text, m)}\"", "closed"
    return forms.assess(pg, q)


def bare(tab, sleep=time.sleep) -> bool:
    """The page loaded but its own styles and scripts did not (their host did not answer). Loaded once more; True when that did not help."""
    for again in (True, False):
        fr = tabs.frames(tab)[0]
        fr.lib("frames")  # brings the helpers in
        if not fr.eval("globalThis.__cbt.bare()"):
            return False
        if again:
            sleep(2)
            tab.goto(tab.url())
            tab.eval(forms.GUARD_JS)
    return True


def posting_only(tab) -> bool:
    """A page with a box or two (a newsletter, a job alert) is not an application form yet."""
    rows = [r for r in tabs.dump(tab) if r.get("kind") != "listbox"]
    return len(rows) < 3 and not any(r.get("kind") in ("file", "password") for r in rows)


def to_form(tab, q: dict, sleep=time.sleep) -> bool:
    """From the posting to its form: a plain Apply link, the form's own address, or a button known to only show the form. False when there is none."""
    for _ in range(20):  # a posting drawn by script is still empty when the page says it has loaded
        frs = tabs.frames(tab)
        href = next((h for h in (fr.lib("applyLink") for fr in frs) if h), None) or quirks.form_url(tab.url(), q)
        sel = frs[0].lib("openButton", q["open_button"]) if q.get("open_button") and not href else None
        if href:
            tab.goto(href)
            break
        if sel:
            d = frs[0].lib("describe", sel)
            guard.check_open(d)
            if d.get("covered"):
                return False
            tab.mouse(*frs[0].at(d["x"], d["y"]))
            break
        if not posting_only(tab):
            return True
        sleep(0.3)
    else:
        return False
    for _ in range(30):  # forms drawn by script take a moment
        if not posting_only(tab):
            break
        sleep(0.3)
    return True


def fill_role(tab, item: dict, prof, me_dir: Path, role: dict, asker=None, mode=None, store=None, sleep=time.sleep, say=lambda s: None) -> dict:
    """The open tab, from the page it is on to the last page. Returns the role's result."""
    q = quirks.for_url(tab.url() or item.get("apply_url") or "", item.get("ats"))
    tab.next_re = quirks.next_re(q)
    memory = tabs.ReviewMemory(Path(me_dir) / "apply" / "review-seen.json")
    tab.review_seen = memory.seen(tab.target_id)
    f = page.Filler(tab, item, prof, me_dir, asker=asker, mode=mode, given=role.get("given"), told=role.get("told"), before=role.get("filled_before"), failed=role.get("failed_before"),
                    keep=bool(role.get("handed")), sleep=sleep)
    res = {"verdict": NEEDS, "reasons": [], "kind": "", "secret": None, "steps": 0}
    tab.b.ours.add(tab.session)
    tab.eval(forms.GUARD_JS)
    tab.eval("window.__callbackHandedOver = false")

    def stop(verdict, *reasons, kind=""):
        res.update(verdict=verdict, reasons=[r for r in reasons if r], kind=kind)

    hop = False
    if systems.system_of(tab.url(), None, item.get("ats")) == "workday":
        r = workday.drive(tab, item, prof.answers, prof.record, q, store=store, sleep=sleep, memory=memory, filler=f)
        res.update(verdict=r["verdict"], reasons=list(r["reasons"]), steps=r["steps"], secret=r.get("account_secret_name"))
        res["kind"] = "login" if r.get("step") == "sign_in" else ""
        for n in r["notes"]:
            f._note(n)
        done = r["step"] == "review" and not r["reasons"]
    else:
        done = False
        for _ in range(10):
            if bare(tab, sleep):
                stop(NEEDS, "the page came without its own styles and scripts, so nothing was filled: open the tab, reload it, and run this again when it looks right", kind="bare_page")
                break
            b = look(tab, q)
            if not hop and (b[2] in ("no_form", "consent_gate") if b else posting_only(tab)):
                hop = True
                if to_form(tab, q, sleep):
                    tab.eval(forms.GUARD_JS)
                    continue
                b = look(tab, q)
            if b and b[2] == "login":
                state, why, res["secret"] = accounts.account_step(tab, item, prof.answers, q.get("ats") or "", store)
                stop(state, *why, kind="login")
                break
            if b:
                stop(b[0], b[1], kind=b[2])
                break
            res["steps"] += 1
            got = f.page()
            if recover.crashed(tab):
                raise CDPError("Page crashed")
            st = tabs.observe(tab, memory)
            nxt = next((x for x in st["buttons"] if tab.next_re.search(x)), None)
            if got["missing"] and nxt:
                break  # the next page opens only when this one is complete
            if not nxt:
                done = True
                if not any(guard.FINAL_RE.search(x) for x in st["buttons"]):
                    stop(NEEDS, "no Submit button found on the page: check the tab", kind="no_submit")
                    done = False
                break
            before = [page.key_of(r) for r in page.read(tab)]
            say(f"page {res['steps']} done")
            r = tabs.nav(tab, "^" + re.escape(nxt) + "$", memory, sleep)
            if r.startswith("refused"):
                done = True
                break
            tab.eval(forms.GUARD_JS)
            if [page.key_of(x) for x in page.read(tab)] == before:
                errs = f._errors()
                stop(NEEDS, *(["the site says: " + "; ".join(errs[:4])] if errs else [f"'{nxt}' did not open the next page: check the tab"]))
                break
            memory_seen = tabs.observe(tab, memory)
            if memory_seen.get("review") and not page.read(tab):
                done = True
                break
    s = page.summary(list(f.fields.values()))
    res.update(asks=s["asks"], clicks=s["clicks"], read_first=s["read_first"], notes=f.notes + s["check"], ai_calls=f.asked_ai)
    open_items = [f"{a['question'][:110]}: {a['why'] or 'not in your record'}" for a in s["asks"]] + s["failed"]
    if res["verdict"] != BLOCKED:
        if open_items:
            res.update(verdict=NEEDS, reasons=res["reasons"] + open_items)
        elif done and not any(page.state(x) in ("ok", "kept") for x in f.fields.values()):
            res.update(verdict=NEEDS, kind="no_form", reasons=["nothing on this page was filled: it may not be the application form. Open the form from the posting, or check the tab"])
        elif done:
            res.update(verdict=JUST, reasons=[])
        elif not res["reasons"] and s["clicks"]:
            res.update(reasons=["this page needs your click before the next one opens: " + "; ".join(s["clicks"])], kind="click_first")
        elif not res["reasons"]:
            res.update(reasons=["check the tab: the form did not reach its last page"])
    res["fields"] = [{**{k: x.get(k) for k in ("label", "section", "kind", "required", "value", "why", "shown", "result")}, "state": page.state(x)} for x in f.fields.values() if not x.get("gone")]
    names = {x["label"] for x in res["fields"]}
    kept = [x for x in role.get("fields") or [] if x.get("kind") == "file" and x.get("state") in ("ok", "kept") and x.get("shown") and x["label"] not in names]
    if kept:  # attached on an earlier run; the upload box has given way to the file's name
        page_names = tabs.page_state(tab).get("all") or ""
        res["fields"] += [{**x, "state": "kept"} for x in kept if x["shown"] in page_names]
    pg = engine.read(tab)
    sent = any(x["kind"] == "file" and x["state"] in ("ok", "kept") for x in res["fields"])
    res["notes"] += [n for n in forms.submit_notes(pg, q if sent else {**q, "parser_junk": False}) if n not in res["notes"]]
    res["ats"] = q.get("ats") or ""
    tab.eval("window.__callbackHandedOver = true")
    tab.b.ours.discard(tab.session)
    with contextlib.suppress(CDPError):
        tab.set_title_prefix(f"[{res['verdict']}]")
    return res


def write_filled(me_dir: Path, row: dict, role: dict) -> None:
    """me/packs/<id>/apply/filled.md: every field, its answer, and where the answer came from."""
    cell = lambda s: " ".join(str(s if s is not None else "").split()).replace("|", "/")[:300]  # noqa: E731
    word = {"ok": "filled", "kept": "was there already", "ask": "open question", "click": "yours to click", "skip": "left empty", "failed": "not kept by the page"}
    lines = [f"# {row.get('title')} at {row.get('company')}", "", f"{role.get('verdict')} · {role.get('at', '')[:16]} · {role.get('url') or ''}", "",
             "| Question | On the form | State | Where it came from |", "|---|---|---|---|"]
    lines += [f"| {cell(f['label'])} | {cell(f.get('shown') or '')} | {word.get(f['state'], f['state'])} | {cell(f.get('why'))} |" for f in role.get("fields") or []]
    p = Path(me_dir) / "packs" / str(row["id"]) / "apply" / "filled.md"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")


# ------------------------------------------------------------------ the run

class Run:
    def __init__(self, prof, me_dir: Path, tracker, port: int | None = None, headless: bool = False, cap: int | None = None, asker=None, mode=None,
                 store=None, out=print, sleep=time.sleep, browser=None):
        self.prof, self.me, self.tr, self.out, self.sleep = prof, Path(me_dir), tracker, out, sleep
        self.port, self.headless, self.cap = port, headless, recover.max_tabs(cap)
        self.asker, self.mode, self.store = asker, mode, store
        self.state = State(me_dir)
        self.b = browser
        self.stamp = _digest(self.me)
        self.touched: list[str] = []

    # ---- browser
    def browser(self) -> Browser:
        if self.b is None:
            from . import open_browser
            self.port, _ = open_browser(self.port, self.headless, self.me / "browser-profile")
            self.b = Browser(self.port)
        me = self.b.base
        with contextlib.suppress(Exception):
            info = self.b.call("Target.getBrowserContexts")  # a dead socket shows here, not in the middle of a form
            del info
        self.state.data["browser"] = me
        return self.b

    def open_ids(self) -> set[str]:
        if self.b is None:
            from . import profile_port
            port = self.port or int(os.environ.get("CALLBACK_CDP_PORT") or 0) or profile_port(self.me / "browser-profile")
            if not port or not tabs.browser_up(port):
                return set()
            self.b = Browser(port)
        return {p["id"] for p in tabs.default_pages(self.b)}

    def row(self, rid: str) -> dict | None:
        return self.tr.get(str(rid))

    # ---- choosing
    def choose(self, ids: list[str], top: int | None) -> tuple[list[str], list[str]]:
        """(roles to work on, lines about roles left out)."""
        said, rows = [], {str(r["id"]): r for r in self.tr.rows()}
        from ..tracker import SENT, company_recent
        if ids:
            pick = [str(i).lstrip("#") for i in ids]
        elif top:
            open_ = [r for r in rows.values() if r.get("status") in PICKED and (r["status"] != "found" or r.get("fit_score")) and (self.state.roles.get(str(r["id"])) or {}).get("verdict") not in (JUST, SENT_V)]
            open_.sort(key=lambda r: -(bank.num(r.get("fit_score")) or 0))
            pick = [str(r["id"]) for r in open_]
        else:
            pick = [i for i, r in self.state.roles.items() if r.get("verdict") in (None, WAITING, NEEDS) or r.get("stage") == "filling"]
            pick += [i for i, r in rows.items() if r.get("status") in ("ready", "filled") and i not in self.state.roles]
        keep: list[str] = []
        for i in dict.fromkeys(pick):
            r = rows.get(i)
            if not r:
                said.append(f"No role #{i} in the tracker.")
                continue
            name = f"#{i} {r.get('company')}"
            if r.get("status") in SENT:
                said.append(f"{name}: already sent{' on ' + r['submitted_at'][:10] if r.get('submitted_at') else ''}. It is not filled again.") if ids else None
                continue
            if r.get("status") in OVER:
                said.append(f"{name}: marked {r['status']}, left alone.") if ids else None
                continue
            same = {str(x["id"]) for x in company_recent(list(rows.values()), r.get("company") or "")} | {
                k for k in keep if rows[k].get("company") == r.get("company")} | {
                k for k, x in self.state.roles.items() if x.get("verdict") == JUST and rows.get(k, {}).get("company") == r.get("company") and k != i}
            if len(same) >= 2:
                said.append(f"{name}: held. Two applications to this employer in 30 days is the limit.")
                continue
            keep.append(i)
            if top and not ids and len(keep) >= top:
                break
        return keep, said

    # ---- one role
    def item(self, row: dict) -> dict:
        pk = self.me / "packs" / str(row["id"])
        pf = pk / "posting.txt"
        return {**row, "apply_url": row.get("apply_route") or row.get("url"), "files": _files(pk, row),
                "description": pf.read_text(encoding="utf-8", errors="replace")[:6000] if pf.is_file() else ""}

    def finish(self, rid: str, res: dict, t0: float | None = None) -> dict:
        row = self.row(rid) or {}
        changes = {JUST: {"status": "ready"}, NEEDS: {"status": "needs_you"}, BLOCKED: {"status": "closed" if res.get("kind") == "closed" else "blocked"}}.get(res["verdict"], {})
        role = self.state.set(rid, company=row.get("company"), title=row.get("title"), stage="done" if res["verdict"] != WAITING else "waiting", at=datetime.now().isoformat(timespec="seconds"),
                              **{k: res.get(k) for k in ("verdict", "reasons", "kind", "asks", "clicks", "read_first", "notes", "ats") if k in res},
                              **({"fields": res["fields"]} if res.get("fields") else {}), **({"seconds": round(time.monotonic() - t0, 1)} if t0 else {}))
        if changes:
            changes["needs_you"] = "; ".join(res.get("reasons") or [])[:900]
            if res.get("secret"):
                changes["account_secret_name"] = res["secret"]
            with contextlib.suppress(KeyError):
                self.tr.update(rid, **changes)
            from .progress import Progress
            f = role.get("fields") or []
            Progress(self.me / "runs" / datetime.now().strftime("%Y-%m-%d") / "_fill").record(
                {"id": rid, "company": row.get("company"), "title": row.get("title"), "url": row.get("apply_route") or row.get("url"), "final_url": role.get("url"), "ats": role.get("ats"),
                 "route": "online", "tab": role.get("tab"), "verdict": res["verdict"], "reasons": res.get("reasons") or [], "notes": res.get("notes") or [],
                 "filled": sum(x["state"] == "ok" for x in f), "fields": len(f), "steps": res.get("steps", 0)})
        if role.get("fields"):
            write_filled(self.me, {**row, "id": rid}, role)
        if rid not in self.touched:
            self.touched.append(rid)
        left = f": {'; '.join(res['reasons'])[:160]}" if res.get("reasons") else ""
        self.out(f"  {res['verdict']}  #{rid} {row.get('company')}{left}")
        return role

    def one(self, rid: str, docs: dict) -> None:
        """Documents are made; open or find the tab and fill it."""
        t0 = time.monotonic()
        row = self.row(rid)
        if docs.get("track"):
            row = self.tr.update(rid, **docs["track"])
        if docs.get("closed"):
            return void(self.finish(rid, {"verdict": BLOCKED, "kind": "closed", "reasons": [docs["closed"] + ". Pick another role."]}))
        if not docs.get("ok"):
            return void(self.finish(rid, {"verdict": NEEDS, "kind": "documents", "reasons": [docs.get("why") or "the documents are not ready"]}))
        item = self.item(row)
        way = systems.route_for(item)
        if way["route"] != systems.TABS:
            from .cli import _routed
            r = _routed(item, way, self.prof, self.prof.guidance)
            v = BLOCKED if way["route"] in (systems.SHEET, systems.YOURS, systems.BY_HAND) else NEEDS
            return void(self.finish(rid, {"verdict": v, "kind": "by_hand", "reasons": r["reasons"]}))
        role = self.state.roles.get(rid) or {}
        for attempt in range(3):
            try:
                live_ids = {p["id"] for p in tabs.default_pages(self.browser())}
                if role.get("tab") in live_ids:
                    tab = self.b.attach(role["tab"])
                    if tab.url() in ("", "about:blank"):
                        self._goto(tab, item)
                else:
                    tid = tabs.new_page(self.b)
                    role = self.state.set(rid, tab=tid, stage="filling", handed=False, company=row.get("company"), title=row.get("title"), verdict=None)
                    tab = self.b.attach(tid)
                    self.b.ours.add(tab.session)
                    self._goto(tab, item)
                role = self.state.set(rid, stage="filling")
                if role.get("handed"):
                    proof = confirmation(tab)
                    if proof:
                        return void(self.sent(rid, tab, proof))
                role["failed_before"] = {f["label"]: f.get("shown") for f in role.get("fields") or [] if f["state"] == "failed" and f.get("shown")}
                role["filled_before"] = {f["label"]: f.get("value") for f in role.get("fields") or [] if f["state"] == "ok"}
                res = fill_role(tab, item, self.prof, self.me, role, self.asker, self.mode, self.store, self.sleep)
                role.pop("filled_before", None)
                role.pop("failed_before", None)
                if recover.crashed(tab):
                    raise CDPError("Page crashed")
                if attempt:
                    res["notes"].append(f"the page crashed; filled again on try {attempt + 1}")
                gone = res["verdict"] == BLOCKED and res["kind"] == "closed"
                self.state.set(rid, url=tab.url(), handed=not gone)
                if gone:
                    tab.close()
                return void(self.finish(rid, res, t0))
            except (CDPError, OSError) as e:
                role.pop("filled_before", None)
                role.pop("failed_before", None)
                self.out(f"  #{rid} {row.get('company')}: {'the page crashed' if recover.is_crash(e) else str(e)[:90]}, trying again")
                self._drop(role)
                role = self.state.set(rid, tab=None)
                self.sleep(1 + attempt)
        self.finish(rid, {"verdict": BLOCKED, "kind": "crash", "reasons": [f"the page crashed or did not load three times. Try later with `callback apply {rid}`, or open it yourself: {item['apply_url']}"]}, t0)

    def _goto(self, tab, item: dict) -> None:
        url = str(item.get("apply_url") or "")
        url = workday.apply_url(forms.greenhouse_direct(url) or url)
        r = tab.call("Page.navigate", {"url": url})
        if r.get("errorText"):
            raise CDPError(f"the page did not load ({r['errorText']})")
        tab.wait_ready(40 if quirks.for_url(url, item.get("ats")).get("slow_pages") else 20)

    def _drop(self, role: dict) -> None:
        """Close the crashed tab, or forget a browser that went away."""
        if self.b is None:
            return
        try:
            if role.get("tab"):
                self.b.call("Target.closeTarget", {"targetId": role["tab"]}, timeout=5)
        except Exception:  # noqa: BLE001
            pass
        self.b.events.clear()
        try:
            self.b.call("Browser.getVersion", timeout=5)
        except Exception:  # noqa: BLE001
            self.b = None

    # ---- all roles
    def go(self, ids: list[str]) -> None:
        ids = self._lost(ids)
        for i in ids:
            r = self.state.roles.get(i) or {}
            if r.get("verdict") in (None, WAITING) and r.get("stage") != "filling":
                self.state.set(i, stage="waiting", verdict=WAITING, company=(self.row(i) or {}).get("company"), title=(self.row(i) or {}).get("title"))
        with ThreadPoolExecutor(1) as pool:  # the next role's documents are made while this role's form is filled
            docs = {}
            def ahead(i):
                if i not in docs:
                    docs[i] = pool.submit(make_documents, self.row(i), self.prof, self.me, self.stamp)
            for n, i in enumerate(ids):
                ahead(i)
                if n + 1 < len(ids):
                    ahead(ids[n + 1])
                row = self.row(i) or {}
                self.out(f"[{n + 1} of {len(ids)}] {row.get('title')} at {row.get('company')}")
                got = docs[i].result()
                if self._full(i) and got.get("ok"):
                    if got.get("track"):
                        self.tr.update(i, **got["track"])
                    self.finish(i, {"verdict": WAITING, "reasons": [f"documents are ready; {self.cap} tabs are open already, so this one opens when you have sent one"]})
                    continue
                self.one(i, got)

    def _full(self, rid: str) -> bool:
        ids = self.open_ids()
        mine = {r["tab"] for i, r in self.state.roles.items() if r.get("tab") in ids and r.get("verdict") not in (SENT_V, BLOCKED) and i != rid}
        return (self.state.roles.get(rid) or {}).get("tab") not in ids and len(mine) >= self.cap

    def _lost(self, ids: list[str]) -> list[str]:
        """A finished form whose tab is gone may have been sent: the person says so before it is filled again."""
        open_, out = self.open_ids(), []
        for i in ids:
            r = self.state.roles.get(i) or {}
            if r.get("handed") and r.get("tab") not in open_ and r.get("verdict") == JUST and not r.get("again"):
                self.finish(i, {"verdict": NEEDS, "kind": "was_it_sent", "asks": [], "clicks": [], "reasons": [
                    f"this form was ready and its tab is closed now. If you sent it: `callback apply --submitted {i}`. If not: `callback apply {i} --again`"]})
                self.state.set(i, was=JUST)
                continue
            if r.get("kind") == "was_it_sent" and not r.get("again"):
                self.touched.append(i)
                continue
            if r.get("again") or r.get("handed") and r.get("tab") not in open_:
                self.state.set(i, handed=False, again=False, kind="", tab=r.get("tab") if r.get("tab") in open_ else None)
            out.append(i)
        return out

    # ---- answers
    def questions(self) -> list[dict]:
        """The open questions of every unfinished role, each asked once."""
        out: list[dict] = []
        for i, r in self.state.roles.items():
            if r.get("verdict") != NEEDS:
                continue
            for a in r.get("asks") or []:
                scope = bank.scope_of(a["question"], a.get("key") or "", r.get("company") or "")
                hit = next((x for x in out if bank.same_question(x["question"], a["question"]) and (x["options"] or []) == (a.get("options") or []) and x["who"] == a["who"]
                            and (scope == "any" or scope == "country" and self._country(x["roles"][0]) == self._country(i) or scope == "company" and x["for"] == r.get("company"))), None)
                if hit:
                    hit["roles"].append(i)
                    continue
                q = {"id": "", "question": a["question"], "options": a.get("options"), "why": a.get("why"), "who": a["who"], "roles": [i], "for": r.get("company"), "key": a.get("key") or "",
                     **({"file": True} if a.get("file") else {})}
                q["id"] = "q" + hashlib.sha1(json.dumps([a["question"], a.get("options"), i if scope == "role" else r.get("company") if scope == "company" else self._country(i) if scope == "country" else ""]).encode()).hexdigest()[:5]
                out.append(q)
        return out

    def _country(self, rid: str) -> str:
        return str((self.row(rid) or {}).get("country") or "")

    def take(self, given) -> tuple[list[str], list[str]]:
        """Answers from the AI in the session. {"id": "answer"} or [{"id", "answer", "from"}]. With "from" (the words of the record)
        the answer is checked against the record; without it, it is the person's own word and is saved for next time."""
        rows = given.get("answers", given) if isinstance(given, dict) else given
        if isinstance(rows, dict):
            rows = [{"id": k, **(v if isinstance(v, dict) else {"answer": v})} for k, v in rows.items()]
        qs = {q["id"]: q for q in self.questions()}
        roles, bad, save = [], [], []
        for x in rows or []:
            q = qs.get(str(x.get("id"))) or next((y for y in qs.values() if bank.same_question(y["question"], str(x.get("question") or ""))), None)
            v = x.get("answer", x.get("value"))
            if not q or v in (None, "", []):
                bad.append(f"{x.get('id') or x.get('question')}: " + ("no such open question" if not q else "no answer given"))
                continue
            opts = q.get("options")
            if opts and not x.get("from") and any(bank.pick_option(opts, y) is None for y in (v if isinstance(v, list) else [v])):
                bad.append(f"{q['question'][:80]}: '{str(v)[:60]}' is not one of the choices ({' / '.join(opts)[:200]})")
                continue
            if q.get("file") and not Path(str(v)).expanduser().is_file():
                bad.append(f"{q['question'][:80]}: no file at {v}")
                continue
            for i in q["roles"]:
                r = self.state.roles[i]
                slot = "given" if x.get("from") else "told"
                r.setdefault(slot, {})[q["question"]] = {"value": v, "from": x["from"]} if x.get("from") else v
                roles.append(i)
            if not x.get("from") and not q.get("file"):
                row = self.row(q["roles"][0]) or {}
                save.append({"question": q["question"], "answer": v, "key": q["key"], "company": row.get("company"), "country": row.get("country"), "role": q["roles"][0]})
        self.state.save()
        if save:
            bank.save_answers(self.me / "answers.yaml", save)
        return list(dict.fromkeys(roles)), bad

    # ---- after Submit
    def sent(self, rid: str, tab=None, proof: dict | None = None) -> None:
        """Mark a role sent: with the page's own words as proof, or on the person's word (then it stays unverified)."""
        row = self.row(rid) or {}
        if proof:
            d = self.me / "packs" / rid / "apply"
            d.mkdir(parents=True, exist_ok=True)
            proof["picture"] = shot(tab, d / "confirmation.jpg") if tab else ""
            (d / "confirmation.json").write_text(json.dumps(proof, indent=1, ensure_ascii=False), encoding="utf-8")
            self.tr.update(rid, status="submitted", submitted_via="your browser", needs_you="")
            self.tr.update(rid, status="confirmed", evidence_kind="page", evidence_ref=f"\"{proof['sentence']}\" ({proof['url'][:200]}, {proof['at'][:16]})")
            self.out(f"  Sent and confirmed  #{rid} {row.get('company')}: the page says \"{proof['sentence'][:120]}\"")
        else:
            self.tr.update(rid, status="submitted", submitted_via="your browser", needs_you="")
            self.out(f"  Sent, on your word  #{rid} {row.get('company')}: no confirmation page seen; the inbox check looks for the email")
        self.state.set(rid, verdict=SENT_V, stage="sent", reasons=[], asks=[], clicks=[], kind="proof" if proof else "word", at=datetime.now().isoformat(timespec="seconds"),
                       company=row.get("company"), title=row.get("title"))
        if rid not in self.touched:
            self.touched.append(rid)
        if tab is not None and proof:
            tab.close()

    def look_for_proof(self) -> list[str]:
        """Every form handed to the person that now shows the site's confirmation."""
        got, open_ = [], self.open_ids()
        for i, r in list(self.state.roles.items()):
            if r.get("handed") and r.get("tab") in open_ and r.get("verdict") in (JUST, NEEDS):
                try:
                    tab = self.b.attach(r["tab"])
                    proof = confirmation(tab)
                    if proof:
                        self.sent(i, tab, proof)
                        got.append(i)
                except CDPError:
                    continue
        return got

    def show(self, rid: str | None = None) -> None:
        """Bring the next finished form to the front."""
        i = rid or next((k for k, r in self.state.roles.items() if r.get("verdict") == JUST and r.get("tab") in self.open_ids()), None)
        tid = (self.state.roles.get(i or "") or {}).get("tab")
        if tid and self.b:
            with contextlib.suppress(CDPError):
                self.b.call("Target.activateTarget", {"targetId": tid})

    # ---- the answer
    def report(self, said: list[str] | None = None) -> dict:
        roles = []
        for i, r in self.state.roles.items():
            if i not in self.touched and r.get("verdict") in (SENT_V, BLOCKED):
                continue
            f = r.get("fields") or []
            roles.append({"id": i, "company": r.get("company"), "title": r.get("title"), "status": r.get("verdict") or WAITING, "reasons": r.get("reasons") or [], "your_clicks": r.get("clicks") or [],
                          "read_before_sending": r.get("read_first") or [], "notes": r.get("notes") or [], "filled": sum(x["state"] == "ok" for x in f), "fields": len(f), "seconds": r.get("seconds"),
                          "details": f"me/packs/{i}/apply/filled.md" if f else ""})
        order = {JUST: 0, NEEDS: 1, BLOCKED: 2, WAITING: 3, SENT_V: 4}
        roles.sort(key=lambda r: order.get(r["status"], 9))
        qs = self.questions()
        n = {k: sum(r["status"] == k for r in roles) for k in order}
        return {"say": ", ".join(f"{v} {k}" for k, v in n.items() if v) or "Nothing to apply to.", "counts": n, "next": self._next(n, qs, roles), "questions": qs, "roles": roles, "left_out": said or []}

    def _next(self, n: dict, qs: list[dict], roles: list[dict]) -> dict:
        mine = [q for q in qs if q["who"] == "record"]
        if mine:
            return {"kind": "answer_from_record", "say": f"{len(mine)} question(s) for you, the AI: answer each one only from me/record.md and me/facts.yaml and copy the exact words that prove it. "
                    "Leave out any the record does not answer; the person gets those next.",
                    "command": "callback apply --answers '[{\"id\": \"...\", \"answer\": \"...\", \"from\": \"exact words of the record\"}]'"}
        if qs:
            return {"kind": "ask", "say": f"Ask the person these {len(qs)} question(s) in one go, with the choices where there are any. Their answers are saved for next time.",
                    "command": "callback apply --answers '{\"<question id>\": \"<their answer>\"}'"}
        ready = [r for r in roles if r["status"] == JUST]
        if ready:
            c = [f"#{r['id']} {r['company']}" for r in ready]
            return {"kind": "person", "say": f"{len(ready)} form(s) are filled in the Callback browser: {', '.join(c)}. The person checks each one, does their own clicks and presses Submit.",
                    "command": "callback apply --submitted"}
        yours = [r for r in roles if r["status"] == NEEDS]
        if yours:
            return {"kind": "person", "say": f"#{yours[0]['id']} {yours[0]['company']}: {'; '.join(yours[0]['reasons'])[:300]}", "command": f"callback apply {yours[0]['id']}"}
        if n.get(WAITING):
            return {"kind": "command", "say": "Roles are waiting for a tab.", "command": "callback apply"}
        left = [f"#{i} {r.get('company')} ({'; '.join(r.get('reasons') or [])[:160]})" for i, r in self.state.roles.items() if r.get("verdict") == BLOCKED]
        if left:
            return {"kind": "done", "say": f"No form is waiting in the browser. Callback cannot finish {', '.join(left)}: the person does it in their own browser, or leaves it.", "command": "callback next"}
        return {"kind": "done", "say": "Nothing is open. Pick more roles, or look for replies.", "command": "callback next"}


def void(_):
    return None


# ------------------------------------------------------------------ practice

PRACTICE = Path(__file__).with_name("practice.html")
PRACTICE_PERSON = {"identity": {"legal_name": "Sam Practice", "first_name": "Sam", "last_name": "Practice", "email": "sam.practice@example.com", "phone": "+1 303 555 0100",
                                "addresses": [{"label": "home", "street": "1 Example Street", "city": "Denver", "region": "CO", "postal": "80000", "country": "US", "use_for": "all"}]},
                   "eligibility": {"age_18_plus": True, "work_authorization": [{"country": "US", "authorized": True, "sponsorship": False}]}}
PRACTICE_WANT = {"First name": "Sam", "Last name": "Practice", "Email": "sam.practice@example.com", "Phone": "+1 303 555 0100", "State": "Colorado",
                 "Are you at least 18 years old?": "Yes", "Country": "United States", "Resume": "practice-resume.txt", "Why do you want this job?": "", "I agree to the terms": ""}


def practice_memo(me_dir: Path) -> dict:
    """What the last practice run on this browser showed; {} when there is none for this version of the browser."""
    from ..build import find_chrome
    try:
        m = json.loads((Path(me_dir) / "browser-profile" / "practice.json").read_text(encoding="utf-8"))
        exe = find_chrome() or ""
        return m if m.get("ok") and m.get("exe") == exe and m.get("mtime") == Path(exe).stat().st_mtime else {}
    except (OSError, ValueError):
        return {}


def practice(b: Browser, me_dir: Path, keep_open: bool = False, sleep=time.sleep) -> dict:
    """Fill a made-up form that lives on this computer with a made-up person's answers, and read every field back."""
    from types import SimpleNamespace
    from ..build import find_chrome
    from ..profile import Record
    d = Path(me_dir) / "browser-profile"
    d.mkdir(parents=True, exist_ok=True)
    cv = d / "practice-resume.txt"
    cv.write_text("Sam Practice is a made-up person.\n", encoding="utf-8")
    tab = tabs.open_tab(b, PRACTICE.resolve().as_uri())
    prof = SimpleNamespace(answers=PRACTICE_PERSON, record=Record(), facts={}, guidance="step_by_step")
    f = page.Filler(tab, {"id": "practice", "company": "Practice Ltd", "country": "US", "files": {"resume": str(cv)}}, prof, Path(me_dir) / "browser-profile", mode="off", sleep=sleep)
    tab.eval(forms.GUARD_JS)
    f.page()
    got = {page.question(r).rstrip(" *"): str(r.get("value") or "") for r in page.read(tab)}
    wrong = [f"{k}: expected '{v}', the form has '{got.get(k, 'no such field')}'" for k, v in PRACTICE_WANT.items()
             if not (page.same({"value": got.get(k, "-"), "kind": "tel" if k == "Phone" else "file" if k == "Resume" else "text"}, v) if v else got.get(k) == "")]
    exe = find_chrome() or ""
    memo = {"ok": not wrong, "fields": len(PRACTICE_WANT), "wrong": wrong, "exe": exe, "mtime": Path(exe).stat().st_mtime if exe else 0, "at": datetime.now().isoformat(timespec="seconds"),
            "picture": shot(tab, d / "practice.jpg")}
    (d / "practice.json").write_text(json.dumps(memo, indent=1), encoding="utf-8")
    if keep_open:
        with contextlib.suppress(CDPError):
            tab.eval("window.__callbackHandedOver = true")
            b.call("Target.activateTarget", {"targetId": tab.target_id})
    else:
        tab.close()
    return memo


def sign_in(run: Run, what: str) -> dict:
    """Open a site for the person to sign in to, in the browser Callback fills forms in. Run it again to check."""
    row = run.row(what.lstrip("#")) if re.fullmatch(r"#?\d+", what) else None
    url = (row.get("apply_route") or row.get("url")) if row else what if "://" in what else "https://" + what
    host = re.sub(r"^https?://(www\.)?|/.*$", "", url)
    sites = run.state.data.setdefault("sites", {})
    b, ids, old = run.browser(), run.open_ids(), sites.get(host) or {}
    tab = b.attach(old["tab"]) if old.get("tab") in ids else tabs.open_tab(b, url)
    needs = any(r.get("kind") == "password" for r in tabs.dump(tab)) or bool(re.search(r"\b(sign|log) in\b", " ".join(tabs.page_state(tab)["buttons"]), re.I))
    sites[host] = {"tab": tab.target_id, "ok": not needs, "at": datetime.now().isoformat(timespec="seconds")}
    run.state.save()
    with contextlib.suppress(CDPError):
        b.call("Target.activateTarget", {"targetId": tab.target_id})
    if needs:
        return {"say": f"{host} is open in the Callback browser and asks for a sign-in.", "next": {"kind": "person", "say": f"The person signs in to {host} in that window. Callback does not see or type the password. The browser "
                "stays signed in for later applications.", "command": f"callback apply --sign-in {what}"}}
    return {"say": f"{host} shows no sign-in box now.", "next": {"kind": "command", "say": "Carry on with the roles.", "command": f"callback apply {row['id'] if row else ''}".strip()}}


# ------------------------------------------------------------------ the command

def add_arguments(p: argparse.ArgumentParser) -> None:
    p.add_argument("ids", nargs="*", help="role numbers from the tracker")
    p.add_argument("--top", type=int, help="the N best picked roles that have not gone out")
    p.add_argument("--answers", help="answers to the open questions: JSON, or a file with it")
    p.add_argument("--submitted", action="store_true", help="the person pressed Submit on these roles (no numbers: find the ones whose page shows a confirmation)")
    p.add_argument("--again", action="store_true", help="the form was not sent: fill it again")
    p.add_argument("--watch", action="store_true", help="stay open: mark each sent form and prepare the next")
    p.add_argument("--minutes", type=float, default=30, help="how long --watch stays (default 30)")
    p.add_argument("--status", action="store_true", help="where every role stands; changes nothing")
    p.add_argument("--practice", action="store_true", help="fill a made-up form on this computer and read it back")
    p.add_argument("--sign-in", metavar="SITE", help="open a site (or a role's site) for the person to sign in to")
    p.add_argument("--json", action="store_true", help="one JSON answer, with the one next action")
    p.add_argument("--yes", action="store_true", help="the person said yes to filling forms in a browser (level L4)")
    p.add_argument("--no-live", action="store_true", help="no headless AI: questions the answers do not cover are listed instead")
    p.add_argument("--max-tabs", type=int, help="most forms open at once (default 6)")
    p.add_argument("--headless", action="store_true", help=argparse.SUPPRESS)
    p.add_argument("--port", type=int, help="debugging port of a browser that is already open")


def read_answers(s: str):
    p = Path(s).expanduser()
    try:
        text = p.read_text(encoding="utf-8") if len(s) < 1000 and p.is_file() else s
    except OSError:
        text = s
    return json.loads(text)


def render(rep: dict) -> str:
    lines = [rep["say"], ""]
    roles = rep.get("roles") or []
    if roles:
        lines += ["| # | Employer | Role | Result | Left for the person |", "|---|---|---|---|---|"]
        for r in roles:
            left = "; ".join(r["reasons"] + r["your_clicks"] + [f"read first: {x}" for x in r["read_before_sending"]]) or ("press Submit" if r["status"] == JUST else "-")
            lines.append(f"| {r['id']} | {r['company'] or ''} | {r['title'] or ''} | {r['status']} | {left.replace('|', '/')[:400]} |")
        lines.append("")
    for x in rep.get("left_out") or []:
        lines.append(f"- {x}")
    if rep.get("questions"):
        lines.append("Open questions:")
        for q in rep["questions"]:
            lines.append(f"- {q['id']}: {q['question']}" + (f" [{' / '.join(q['options'])[:300]}]" if q.get("options") else "") + f" (for {q['for']}{' and ' + str(len(q['roles']) - 1) + ' more' if len(q['roles']) > 1 else ''})")
        lines.append("")
    n = rep["next"]
    lines += [f"Next: {n['say']}", f"Then: {n['command']}"]
    return "\n".join(lines)


def main(a, out=print, asker=None, mode=None, store=None) -> int:
    from ..profile import load
    from ..tracker import open_tracker
    prof, me_dir = load(), paths.me_dir()
    line = (lambda s: None) if a.json else out

    def answer(rep: dict, code: int = 0) -> int:
        nxt = rep.get("next") or {}
        if a.yes and not prof.permission("L4") and re.match(r"callback apply(?! --(yes|submitted|status))", str(nxt.get("command") or "")):
            nxt["command"] = nxt["command"].replace("callback apply", "callback apply --yes", 1)  # the same yes, for the rest of this round
        out(json.dumps(rep, indent=1, ensure_ascii=False, default=str) if a.json else render(rep))
        return code

    def no(say: str, kind: str = "person", command: str = "callback next") -> int:
        return answer({"say": say, "next": {"kind": kind, "say": say, "command": command}, "roles": []}, 1)
    if paths.is_killed():
        return no("Callback is switched off (me/CALLBACK-OFF is there). Remove that file to go on.", command="callback schedule start")
    run = Run(prof, me_dir, open_tracker(prof.answers.get("tracker")), a.port, a.headless, a.max_tabs, asker, mode or ("agent" if a.no_live else None), store, line)
    if a.status:
        run.touched = list(run.state.roles)
        return answer(run.report())
    if not a.practice and not a.submitted and not prof.permission("L4") and not a.yes:
        return no("Filling forms in a browser is level L4, and it is off. Ask the person: may Callback open a browser window and fill application forms for you? You check and press Submit every time. "
                  "On a yes, add --yes, or save the permission.", "ask", ("callback apply --yes " + " ".join([*a.ids, *(["--top", str(a.top)] if a.top else [])])).strip())
    try:
        with one_at_a_time(me_dir):
            return _main(a, run, answer, no)
    except Busy as e:
        return no(str(e))
    except (RuntimeError, CDPError) as e:
        return no(f"The browser stopped: {e}", "command", "callback apply")


def _main(a, run: Run, answer, no) -> int:
    if a.practice:
        m = practice(run.browser(), run.me, keep_open=not a.headless, sleep=run.sleep)
        if m["ok"]:
            return answer({"say": f"The practice form came out right: {m['fields']} of {m['fields']} fields read back as they should. Two were left empty on purpose: the terms box and the question only a person can answer.",
                           "picture": m["picture"], "next": {"kind": "command", "say": "The window that opened shows what a filled form looks like. Real ones look the same, and the person presses Submit.",
                                                             "command": "callback apply --top 3"}})
        return no("The practice form did not come out right, so no real form is filled yet: " + "; ".join(m["wrong"]), "command", "callback repair")
    if a.sign_in:
        return answer(sign_in(run, a.sign_in))
    if a.submitted:
        got = run.look_for_proof()
        for i in [str(x).lstrip("#") for x in a.ids]:
            r = run.row(i)
            if not r:
                run.out(f"No role #{i} in the tracker.")
            elif i not in got and r.get("status") not in ("submitted", "confirmed", "replied", "interview", "offer", "accepted", "rejected"):
                run.sent(i)
        if not a.ids and not got:
            open_ = [f"#{i} {r.get('company')}" for i, r in run.state.roles.items() if r.get("verdict") == JUST]
            rep = run.report()
            rep["say"] = "No page shows a confirmation yet."
            rep["next"] = {"kind": "ask", "say": "Ask the person which of these they sent: " + (", ".join(open_) or "none is open"), "command": "callback apply --submitted <numbers>"}
            return answer(rep)
        waiting = [i for i, r in run.state.roles.items() if r.get("verdict") == WAITING]
        if waiting and (run.prof.permission("L4") or a.yes):
            run.go(waiting)
        run.show()
        return answer(run.report())
    said: list[str] = []
    if a.answers:
        try:
            ids, bad = run.take(read_answers(a.answers))
        except ValueError as e:
            return no(f"The answers are not valid JSON ({e}).", "command", "callback apply --status --json")
        said += bad
        ids += [i for i in map(str, a.ids) if i not in ids]
    else:
        run.look_for_proof()
        if a.again:
            for i in a.ids:
                run.state.set(str(i), again=True)
        ids, said = run.choose(a.ids, a.top)
        if not ids and not run.state.roles:
            rep = run.report(said)
            rep["next"] = {"kind": "command", "say": "No role is picked yet.", "command": "callback score"}
            return answer(rep, 1 if a.ids else 0)
    if ids:
        if not practice_memo(run.me):
            run.out("First a practice form on this computer.")
            m = practice(run.browser(), run.me, sleep=run.sleep)
            if not m["ok"]:
                return no("The practice form did not come out right, so no real form is filled yet: " + "; ".join(m["wrong"]), "command", "callback repair")
        run.go(ids)
    if a.watch:
        watch(run, a.minutes)
    run.show()
    return answer(run.report(said))


def watch(run: Run, minutes: float) -> None:
    end = time.monotonic() + minutes * 60
    run.show()
    while time.monotonic() < end and not paths.is_killed():
        if run.look_for_proof():
            waiting = [i for i, r in run.state.roles.items() if r.get("verdict") == WAITING]
            if waiting:
                run.go(waiting)
            run.show()
        if not any(r.get("verdict") in (JUST, WAITING) for r in run.state.roles.values()):
            return
        run.sleep(3)
