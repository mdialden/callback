"""Fill one real application form with a made-up person, behind the fence, and never send it.

    python3 tests/live_forms/run.py <form.json> <folder for the evidence>

form.json, kept outside the repo (it names an employer): {"system": "ashby", "url", "company", "title", "location", "country", "text",
"pages": extra page addresses that may load, "record": [{"question": regex, "answer", "from"}], "person": [{"question": regex, "answer"}]}

What runs is `callback apply` itself, in a temporary home with a temporary me/. The browser is started here, behind fence.py, in the
profile where Callback looks for it. "record" is what the AI in the session would answer, "person" what the person would say.
A visible bot check ends the run at once (boxes.py). Run look.py and prove.py first. Read systems.json: a form system without rules that were proved there is not used.
"""
from __future__ import annotations

import base64
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path[:0] = [str(ROOT), str(HERE)]

PERSON = {"Jordan Pike": "Casey Testperson", "jordan.pike@example.com": "casey.testperson@example.com", "+1 303 555 0177": "+1 303 555 0142", "example-jordan-pike": "example-casey-testperson-000",
          "Ridgeway Outdoor Supply (fictional)": "Test Employer One (fictional)", "Copperline Events (fictional)": "Test Employer Two (fictional)", "Front Range University (fictional)": "Test University (fictional)",
          "Ridgeway": "Test Employer One", "links: {": "links: {portfolio: \"https://example.com/casey-testperson\", "}
MARKERS = ["testperson", "5550142", "555-0142", "555 0142"]
FIRST_LINE = "SOFTWARE TEST. NOT A REAL APPLICATION. This person does not exist."
RESUME = f"""<body style="font:12pt sans-serif"><p><b>{FIRST_LINE}</b></p><h1>Casey Testperson</h1><p>casey.testperson@example.com, +1 303 555 0142, Denver, CO</p>
<h2>Experience</h2><p>Marketing Operations Specialist, Test Employer One (fictional), 04/2022 to present</p><p>Marketing Coordinator, Test Employer Two (fictional), 06/2020 to 03/2022</p>
<h2>Education</h2><p>BA, Communication, Test University (fictional), 05/2020</p></body>"""
# What the page holds, read without Callback's own reader.
READ = r"""(() => { const out = []; const T = (s) => (s || '').replace(/\s+/g, ' ').trim();
  const walk = (root) => { for (const e of root.querySelectorAll('*')) { if (e.shadowRoot) walk(e.shadowRoot);
    if (!e.matches('input:not([type=hidden]), textarea, select')) continue; const r = e.getBoundingClientRect(); const id = e.name || e.id || e.getAttribute('aria-label') || '';
    const lab = T((e.labels && e.labels[0] || {}).innerText).slice(0, 90); let v = e.type === 'checkbox' || e.type === 'radio' ? (e.checked ? 'CHECKED ' + e.value : '') : e.type === 'file' ? [...e.files].map(f => f.name).join(',')
      : e.tagName === 'SELECT' ? T((e.options[e.selectedIndex] || {}).text) : e.value;
    const c = e.closest('[class*=control]'); if (c && c.querySelector('[class*=single-value], [class*=multi-value], [class*=singleValue], [class*=multiValue]')) v += ' SHOWS ' + T(c.innerText).slice(0, 120);
    out.push([e.type, id, lab, v, r.width > 1 && r.height > 1 ? '' : 'not visible']); } }; walk(document);
  const names = [...new Set((document.body.innerText.match(/[^\s/]+\.pdf/g) || []))]; return {url: location.href, fields: out, files_named_on_the_page: names, buttons: [...document.querySelectorAll('button')].filter(b => b.getBoundingClientRect().width).map(b => T(b.innerText) + (b.getAttribute('aria-pressed') === 'true' || /active|selected/i.test(b.className) ? ' [ON]' : '')).filter(Boolean)}; })()"""


def setup(home: Path, form: dict) -> Path:
    from callback.build import html_to_pdf
    from callback.fill.apply import _digest
    from callback.tracker import open_tracker
    me = home / "me"
    shutil.copytree(ROOT / "examples" / "demo-persona-marketing", me)
    for n in ("tracker.csv", "tracker-events.csv"):
        (me / n).unlink(missing_ok=True)
    for n in ("answers.yaml", "record.md"):
        t = (me / n).read_text(encoding="utf-8")
        for a, b in PERSON.items():
            t = t.replace(a, b)
        (me / n).write_text(t, encoding="utf-8")
    os.environ["CALLBACK_ME"] = str(me)
    row = open_tracker(None).add([{k: form[k] for k in ("company", "title", "url", "country", "location")} | {"apply_url": form["url"], "ats": form["system"], "pay": form.get("pay", "")}])[0]
    pk = me / "packs" / str(row["id"])
    pk.mkdir(parents=True)
    (pk / "resume.html").write_text(RESUME, encoding="utf-8")
    ok, why = html_to_pdf(pk / "resume.html", pk / "software-test-resume.pdf")
    if not ok:
        raise SystemExit(f"no resume: {why}")
    (pk / "pack.json").write_text(json.dumps({"ready": True, "files": {"resume": "software-test-resume.pdf"}}), encoding="utf-8")
    (pk / "made-from").write_text(_digest(me), encoding="utf-8")
    (pk / "posting.txt").write_text(form.get("text") or f"{form['title']}\n{form['company']}", encoding="utf-8")
    open_tracker(None).update(str(row["id"]), resume_file="software-test-resume.pdf", status="ready")
    return me


RUNNING: list[subprocess.Popen] = []


def callback(*args) -> dict:
    p = subprocess.Popen([sys.executable, "-m", "callback", "apply", *args, "--headless", "--yes", "--no-live", "--json"], cwd=ROOT, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    RUNNING[:] = [p]
    out, err = p.communicate(timeout=900)
    try:
        return json.loads(out)
    except ValueError:
        return {"not_json": out[-2000:], "stderr": err[-2000:]}


def stop_filling(found: list[str]) -> None:
    """A bot check is on show: the filler ends now, and nothing more is done on this form."""
    print("BOT CHECK ON SHOW, stopped:", found, flush=True)
    for p in RUNNING:
        p.kill()


def read_back(port: int, out: Path, name: str) -> None:
    from callback.fill import tabs
    from callback.fill.cdp import Browser, CDPError
    b = Browser(port)
    for t in tabs.default_pages(b):
        if not t["url"].startswith("http"):
            continue
        tab = b.attach(t["id"])
        got = []
        for fr in tabs.frames(tab):
            try:
                got.append(fr.eval(READ, 5 if got else 30))
            except CDPError as e:  # the frame of a bot check may not answer
                got.append({"url": fr.url, "fields": [], "files_named_on_the_page": [], "buttons": [], "error": str(e)})
        (out / f"{name}.page.json").write_text(json.dumps(got, indent=1, ensure_ascii=False), encoding="utf-8")
        for i, fr in enumerate(tabs.frames(tab)):  # what the site itself says about the filled form
            if not got[i].get("error"):
                (out / f"{name}.frame{i}.html").write_text(fr.eval("document.documentElement.outerHTML") or "", encoding="utf-8")
        h = int(tab.call("Page.getLayoutMetrics")["cssContentSize"]["height"])
        tab.call("Emulation.setDeviceMetricsOverride", {"width": 1000, "height": min(h, 7000), "deviceScaleFactor": 1, "mobile": False})
        time.sleep(1)
        (out / f"{name}.png").write_bytes(base64.b64decode(tab.call("Page.captureScreenshot", {"format": "png"})["data"]))
        tab.call("Emulation.clearDeviceMetricsOverride")
    b.close()


def main() -> int:
    from boxes import Watch
    from fence import Fence
    form, out = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8")), Path(sys.argv[2]).resolve()
    out.mkdir(parents=True)
    if shutil.disk_usage(out).free < 3e9:
        raise SystemExit("less than 3 GB free")
    rules = json.loads((HERE / "systems.json").read_text(encoding="utf-8"))[form["system"]]
    if form.get("pages"):
        rules["pages"] = f"{rules['pages']}|{form['pages']}"
    home = Path(tempfile.mkdtemp(prefix="cb-live-"))
    screen = home / "screen"  # stands in for every window and note
    screen.write_text(f"#!/bin/sh\necho \"$@\" >> {out}/screen.txt\n")
    screen.chmod(0o755)
    for k in [k for k in os.environ if k.startswith(("CALLBACK_", "CLAUDE"))]:
        del os.environ[k]
    os.environ.update(HOME=str(home), CALLBACK_SCREEN=str(screen), CALLBACK_AI="agent")
    fence = None
    try:
        me = setup(home, form)
        fence = Fence(me / "browser-profile", rules, out / "network.jsonl", MARKERS)
        port = fence.start()
        watch = Watch(port, stop_filling)
        watch.start()
        rep = callback("1")
        (out / "1-first.json").write_text(json.dumps(rep, indent=1, ensure_ascii=False), encoding="utf-8")
        read_back(port, out, "1-first")
        for n in (2, 3):  # an answer can open another question
            ans = []
            if watch.found:
                break
            for q in rep.get("questions") or []:
                for who in ("record", "person"):
                    hit = next((x for x in form.get(who) or [] if re.search(x["question"], q["question"], re.I)), None)
                    if hit and (who == q["who"] or who == "person"):
                        ans.append({"id": q["id"], **{k: hit[k] for k in ("answer", "from") if k in hit}})
                        break
            if not ans:
                break
            rep = callback("--answers", json.dumps(ans))
            (out / f"{n}-answered.json").write_text(json.dumps({"answers": ans, "report": rep}, indent=1, ensure_ascii=False), encoding="utf-8")
            read_back(port, out, f"{n}-answered")
        for f in me.glob("packs/*/apply/filled.md"):
            shutil.copy(f, out)
        shutil.copy(me / "apply" / "state.json", out)
        sent = [r for r in fence.seen if r["kind"] == "page" and r["how"] != "opened the form"]
        watch.on = False
        print(json.dumps({"bot_check": watch.found, "looked_for_one": watch.looks, "did_not_load": [r["url"][:120] for r in fence.seen if r["kind"] in ("did not load", "no connection")], "say": rep.get("say"), "verdict": [r["status"] for r in rep.get("roles") or []], "tried_to_send": sent, "let_through": [[r["tag"], r["method"], r["url"][:120], r["bytes"]] for r in fence.seen if r["kind"] == "let through"],
                          "refused_on_the_form_system": [[r["tag"], r["method"], r["url"][:120]] for r in fence.seen if r["kind"] == "refused" and re.search(rules["pages"].split("|")[0].split("/", 3)[2].strip("^"), r["url"])]}, indent=1))
    finally:
        if fence:
            fence.stop()
        shutil.rmtree(home, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
