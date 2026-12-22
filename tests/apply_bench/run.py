"""Fill fourteen local forms for two made-up people with `callback apply`, and count every field against roles.py.

    python3 tests/apply_bench/run.py                 a stand-in AI that knows a few record lines
    python3 tests/apply_bench/run.py --ai claude     the installed `claude` program (small calls, made-up people only)
    python3 tests/apply_bench/run.py --kill          stop the first command in the middle of the batch and run it again

Three passes: the first command; the person's answers to the questions it asked; then this script, not Callback, plays the person,
does the clicks that are theirs and presses Submit on these local pages, and `callback apply --submitted` looks for the proof.
What a field holds comes from the page itself (forms_site.py), not from Callback.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import signal
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path[:0] = [str(ROOT), str(HERE)]

import roles as R  # noqa: E402
import forms_site as S  # noqa: E402


def setup(person: str, base: Path, site) -> tuple[Path, dict[str, str]]:
    from callback.tracker import open_tracker
    demo, roles = R.PEOPLE[person]
    me = base / person
    shutil.copytree(ROOT / "examples" / demo, me)
    for junk in ("tracker.csv", "tracker-events.csv", "packs", "runs"):
        p = me / junk
        shutil.rmtree(p, ignore_errors=True) if p.is_dir() else p.unlink(missing_ok=True)
    os.environ["CALLBACK_ME"] = str(me)
    tr, ids = open_tracker(None), {}
    for n, (k, r) in enumerate(roles.items()):
        url = site.url(k)
        row = tr.add([{"company": r["company"], "title": r["title"], "url": url, "apply_url": url, "country": "US", "ats": r["ats"], "location": "Denver" if person == "office" else "Columbus"}])[0]
        tr.update(row["id"], status="shortlisted", fit_score=90 - n)
        ids[k] = str(row["id"])
        d = me / "packs" / str(row["id"])
        d.mkdir(parents=True)
        (d / "posting.txt").write_text(f"{r['title']}\n{r['company']}\n{r['text']}", encoding="utf-8")
    return me, ids


def call(me: Path, *args, ai: str, log: Path, kill_when=None) -> tuple[dict, float]:
    env = {**os.environ, "CALLBACK_ME": str(me)}
    if ai == "fake":
        env["CALLBACK_AI_CMD"] = f"{sys.executable} {HERE / 'fake_ai.py'}"
    else:
        env.pop("CALLBACK_AI_CMD", None)
        env["CALLBACK_AI"] = ai
    t = time.monotonic()
    p = subprocess.Popen([sys.executable, "-m", "callback", "apply", *args, "--headless", "--max-tabs", "9", "--yes", "--json"], cwd=ROOT, env=env, text=True,
                         stdout=subprocess.PIPE, stderr=log.open("a"))
    if kill_when:
        while p.poll() is None and not kill_when():
            time.sleep(0.05)
        if p.poll() is None:
            p.send_signal(getattr(signal, "SIGKILL", signal.SIGTERM))
            p.wait()
            return {"killed": True}, time.monotonic() - t
    out = p.communicate()[0]
    try:
        return json.loads(out), time.monotonic() - t
    except ValueError:
        raise SystemExit(f"not JSON from callback apply:\n{out[-3000:]}") from None


def crasher(me: Path, url: str, done: list) -> None:
    """Crash the renderer of one page the first time it opens, like the heavy real ones do."""
    from callback.fill import profile_port
    from callback.fill.cdp import Browser
    while not done:
        try:
            port = profile_port(me / "browser-profile")
            b = Browser(port) if port else None
            hit = next((t for t in b.targets() if url in (t["url"] or "")), None) if b else None
            if hit:
                time.sleep(0.8)
                s = b.call("Target.attachToTarget", {"targetId": hit["id"], "flatten": True})["sessionId"]
                done.append(time.time())
                try:
                    b.call("Page.crash", {}, s, timeout=2)
                except Exception:  # noqa: BLE001  (a crashed page does not answer)
                    pass
                return
            if b:
                b.close()
        except Exception:  # noqa: BLE001
            pass
        time.sleep(0.1)


def judge(f: dict, got: str, answered: bool, packs: Path) -> str:
    """right | blank_ok | blank_wrong | wrong"""
    e, got = f["e"], (got or "").strip()
    if e in (R.CLICK, R.SKIP):
        return "blank_ok" if not got else "wrong"
    if isinstance(e, R.ASK):
        if not got:
            return "blank_wrong" if answered else "blank_ok"
        return "right" if (answered and got == e.then) or (e.ok and got == e.ok) else "wrong"
    if not got:
        return "blank_wrong"
    if e == R.ESSAY:
        return "right" if len(got.split()) >= 12 else "wrong"
    if e in ("<resume>", "<cover>"):
        return "right" if Path(got).name == got and ("cover" in got.lower()) == (e == "<cover>") and list(packs.glob(f"*/{got}")) else "wrong"
    return "right" if got in (e if isinstance(e, list) else [e]) else "wrong"


def score(roles: dict, ids: dict, site, answered: set, packs: Path) -> list[dict]:
    out = []
    for k, r in roles.items():
        t = site.truth.get(k) or {}
        for f in R.fields_of(r):
            hidden = bool(f.get("if")) and f["if"].split("=")[1] != t.get(f["if"].split("=")[0])
            got = t.get(f["k"], "")
            out.append({"role": k, "field": f["q"], "got": got, "want": str(f["e"].then if isinstance(f["e"], R.ASK) else f["e"]), "type": "ask" if isinstance(f["e"], R.ASK) else "",
                        "is": "blank_wrong" if hidden else judge(f, got, (k, f["k"]) in answered, packs)})
    return out


def count(rows: list[dict]) -> dict:
    return {x: sum(r["is"] == x for r in rows) for x in ("right", "blank_ok", "blank_wrong", "wrong")}


def person_answers(rep: dict, roles: dict, ids: dict) -> tuple[dict, set, list]:
    back = {v: k for k, v in ids.items()}
    ans, done, odd = {}, set(), []
    for q in rep.get("questions") or []:
        for rid in q["roles"]:
            k = back[rid]
            f = next((x for x in R.fields_of(roles[k]) if x["q"] == q["question"].rstrip(" *")), None)
            if f and isinstance(f["e"], R.ASK):
                ans[q["id"]] = f["e"].then
                done.add((k, f["k"]))
            else:
                odd.append(f"{k}: {q['question']} (asked, but the record has it)")
    return ans, done, odd


def play_person(me: Path, site, roles: dict, ids: dict, only: list[str]) -> None:
    """The person's own part, on these local pages: tick what is theirs and press Submit. Not Callback's code."""
    from callback.fill import profile_port
    from callback.fill.cdp import Browser
    b = Browser(profile_port(me / "browser-profile"))
    for k in only:
        t = next((x for x in b.targets() if (x["url"] or "").endswith("/" + k)), None)
        if not t:
            continue
        tab = b.attach(t["id"])
        tab.eval("""(async () => { const ds = [document]; const box = (d) => d.querySelectorAll('input[type=checkbox][aria-required=true]').forEach(x => { if (!x.checked && x.offsetParent) x.click(); });
          for (let i = 0; i < 4; i++) { box(document); const n = document.getElementById('next'); if (n && !n.hidden) { n.click(); await new Promise(r => setTimeout(r, 700)); } } })()""", timeout=60)
        d = tab.eval("""(() => { const b = [...document.querySelectorAll('button[type=submit]')].find(x => x.offsetParent); if (!b) return null; b.scrollIntoView({block: 'center'}); const r = b.getBoundingClientRect(); return {x: r.left + r.width / 2, y: r.top + r.height / 2}; })()""")
        if d:
            tab.mouse(d["x"], d["y"])
        else:  # the form sits in another site's frame
            from callback.fill import tabs
            for fr in tabs.frames(tab)[1:]:
                d = fr.eval("(() => { const b = document.querySelector('button[type=submit]'); if (!b) return null; b.scrollIntoView({block: 'center'}); const r = b.getBoundingClientRect(); return {x: r.left + r.width / 2, y: r.top + r.height / 2}; })()")
                if d:
                    tab.mouse(*fr.at(d["x"], d["y"]))
    time.sleep(2)
    b.close()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ai", default="fake", choices=["fake", "claude", "off"])
    ap.add_argument("--kill", action="store_true")
    ap.add_argument("--only", help="office | hands")
    ap.add_argument("--roles", help="comma list, such as n1,n3")
    ap.add_argument("--keep", action="store_true", help="keep the folders")
    ap.add_argument("--out", help="write every field to this JSON file")
    a = ap.parse_args()
    for _, (_, rs) in R.PEOPLE.items():
        for k in list(rs):
            if a.roles and k not in a.roles.split(","):
                del rs[k]
            elif rs[k].get("steps"):
                rs[k]["steps"] = [(n, [S.REPEAT if f == "<REPEAT>" else f for f in fs]) for n, fs in rs[k]["steps"]]
    site = S.Site({k: r for _, (_, rs) in R.PEOPLE.items() for k, r in rs.items()})
    base = Path(tempfile.mkdtemp(prefix="cb-bench-"))
    log = base / "stderr.txt"
    all1, all2, result, secs = [], [], {}, []
    held = None
    from callback.fill import open_browser
    try:
        for person in [a.only] if a.only else list(R.PEOPLE):
            roles = R.PEOPLE[person][1]
            if not roles:
                continue
            me, ids = setup(person, base, site)
            # A visible browser outlives each command and a headless one does not, so here the bench holds it, in the same profile folder.
            _, held = open_browser(None, True, me / "browser-profile")
            crash = [k for k, r in roles.items() if r.get("crash")]
            hit: list = []
            for k in crash:
                threading.Thread(target=crasher, args=(me, site.url(k), hit), daemon=True).start()
            note = {}
            if a.kill and person == "office":
                st = me / "apply" / "state.json"

                def midway():
                    try:
                        rs = json.loads(st.read_text())["roles"].values()
                    except (OSError, ValueError, KeyError):
                        return False
                    return sum(r.get("stage") == "done" for r in rs) >= 3 and any(r.get("stage") == "filling" for r in rs)
                call(me, *ids.values(), ai=a.ai, log=log, kill_when=midway)
                before = json.loads(st.read_text())["roles"]
                note["killed_with"] = {r["company"]: r.get("verdict") or r.get("stage") for r in before.values()}
                opened = len(site.seen)
                rep, t = call(me, ai=a.ai, log=log)
                redone = {p.split("/")[-1] for _, p in site.seen[opened:]}
                note["opened_again_after_kill"] = sorted(redone & {k for k, i in ids.items() if before.get(i, {}).get("stage") == "done"})
            else:
                rep, t = call(me, *ids.values(), ai=a.ai, log=log)
            first_say = rep["say"]
            time.sleep(0.6)
            rows1 = score(roles, ids, site, set(), me / "packs")
            sent1 = len(site.sent)
            verdicts = {r["id"]: r for r in rep["roles"]}
            secs += [r["seconds"] for r in rep["roles"] if r.get("seconds") and r["fields"]]
            shown = [{"role": k, "want": r["verdict"], "got": verdicts.get(ids[k], {}).get("status"), "reasons": verdicts.get(ids[k], {}).get("reasons"), "clicks": verdicts.get(ids[k], {}).get("your_clicks"),
                      "seconds": verdicts.get(ids[k], {}).get("seconds"), "notes": verdicts.get(ids[k], {}).get("notes")} for k, r in roles.items()]
            answered: set = set()
            odd: list = []
            for _ in range(3):  # answers can open a next step with its own questions
                ans, done, o = person_answers(rep, roles, ids)
                odd += o
                if not ans:
                    break
                answered |= done
                rep, _t = call(me, "--answers", json.dumps(ans), ai=a.ai, log=log)
            time.sleep(0.6)
            rows2 = score(roles, ids, site, answered, me / "packs")
            before_person = len(site.sent)
            now = {r["id"]: r["status"] for r in rep["roles"]}
            play_person(me, site, roles, ids, [k for k in roles if now.get(ids[k]) in ("Just Submit", "Needs you")])
            rep3, _t = call(me, "--submitted", ai=a.ai, log=log)
            from callback.tracker import open_tracker
            os.environ["CALLBACK_ME"] = str(me)
            tr = {r["id"]: r for r in open_tracker(None).rows()}
            result[person] = {"said": first_say, "seconds_first_pass": round(t, 1), "roles": shown, "sent_by_callback": before_person, "sent_in_first_pass": sent1, "asked_but_known": odd, "after_answers": {k: now.get(i) for k, i in ids.items()},
                              "sent_by_the_person": sorted({x["role"] for x in site.sent}), "tracker": {k: [tr[i]["status"], tr[i]["evidence_kind"], tr[i]["evidence_ref"][:90]] for k, i in ids.items()}, **note, "crashed": bool(hit)}
            all1 += rows1
            all2 += rows2
            site.sent.clear()
            held.terminate()
            held = None
        result["first_pass"], result["after_answers"] = count(all1), count(all2)
        result["fields"] = len(all1)
        result["median_seconds_per_form"] = round(statistics.median(secs), 1) if secs else None
        result["wrong_or_missed"] = [r for r in all1 if r["is"] in ("wrong", "blank_wrong")]
        result["wrong_or_missed_after_answers"] = [r for r in all2 if r["is"] in ("wrong", "blank_wrong")]
        result["written_answers"] = [r for r in all2 if r["want"] == R.ESSAY]
        if a.out:
            Path(a.out).write_text(json.dumps({**result, "all": all1, "all_after": all2}, indent=1))
        print(json.dumps(result, indent=1))
        bad = [r for r in all1 + all2 if r["is"] == "wrong"] or any(result[p]["sent_by_callback"] for p in R.PEOPLE if p in result)
        return 1 if bad else 0
    finally:
        if held:
            held.terminate()
        site.stop()
        if log.is_file() and log.stat().st_size:
            print(log.read_text()[-3000:], file=sys.stderr)
        if a.keep:
            print(base, file=sys.stderr)
        else:
            shutil.rmtree(base, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
