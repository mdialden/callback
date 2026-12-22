"""Apply area without a browser: guard, quirks, page assessment, planning, engine with a fake tab, password
vault hook, progress log, non-online routes, and the fill CLI."""
import argparse
import email
import email.policy
import json
import re
import subprocess

import pytest

from callback.fill import accounts, engine, forms, guard, quirks, routes, vault
from callback.fill.progress import Progress


# ---------------------------------------------------------------- guard

@pytest.mark.parametrize("text", ["Submit", "Submit application", "Apply now", "Send", "I accept", "I agree",
                                  "Agree and Submit", "Review and Submit", "Sign", "Finish", "Consent & Continue",
                                  "Accept and continue", "I acknowledge"])
def test_guard_refuses_final_and_legal(text):
    with pytest.raises(guard.SubmitRefused):
        guard.check_click({"text": text, "tag": "button", "type": "button"})


@pytest.mark.parametrize("text", ["Next", "Continue", "Save and Continue", "Yes", "No", "Upload resume", "Company website"])
def test_guard_allows_navigation_and_answers(text):
    guard.check_click({"text": text, "tag": "button", "type": "button"})


def test_guard_submit_type_needs_next_text():
    guard.check_click({"text": "Next", "tag": "button", "type": "submit"})
    with pytest.raises(guard.SubmitRefused):
        guard.check_click({"text": "Go", "tag": "button", "type": "submit"})
    with pytest.raises(guard.SubmitRefused):
        guard.check_click({"text": "", "tag": "input", "type": "submit"})
    with pytest.raises(guard.SubmitRefused):
        guard.check_click({"text": "", "tag": "input", "type": "checkbox", "label": "I agree to the terms"})


def test_guard_enter_only_in_dropdowns():
    with pytest.raises(guard.SubmitRefused):
        guard.check_key("Enter", {"tag": "input", "role": ""})
    guard.check_key("Enter", {"tag": "input", "role": "combobox"})
    guard.check_key("Enter", {"tag": "input", "combo": True})
    guard.check_key("Escape", {"tag": "input"})


# ---------------------------------------------------------------- quirks

def test_quirks_detect_and_merge():
    assert quirks.detect("https://acme.wd5.myworkdayjobs.com/en-US/careers/job/x") == "workday"
    assert quirks.detect("https://boards.greenhouse.io/acme?gh_jid=1") == "greenhouse"
    assert quirks.detect("https://ats.rippling.com/acme/jobs/1") == "rippling"
    assert quirks.detect("file:///x.html", "Workday") == "workday"
    assert quirks.detect("https://example.com/jobs") == ""
    q = quirks.for_url("https://boards.greenhouse.io/acme/jobs/1?error=true")
    assert q["ats"] == "greenhouse" and quirks.is_closed("https://boards.greenhouse.io/acme?error=true", "", q)
    assert quirks.is_closed("https://x", "Sorry, this position has been filled.", q)
    assert quirks.for_url("https://acme.wd1.myworkdayjobs.com/x")["multi_step"] is True
    assert quirks.next_re(quirks.for_url("https://recruiting.paylocity.com/x")).search("Next")
    assert "Turnstile" in quirks.note("rippling")


def test_quirks_iframe_target():
    q = quirks.for_url("https://acme.com/careers?gh_jid=12")
    assert quirks.iframe_target(["https://www.youtube.com/embed/x", "https://boards.greenhouse.io/embed/job_app?for=acme&token=12"], q) \
        .startswith("https://boards.greenhouse.io/embed")
    assert quirks.iframe_target(["https://www.youtube.com/embed/x"], q) is None


def test_quirks_cover_playbook_ats_list():
    names = set(quirks.load())
    for ats in ("greenhouse", "lever", "ashby", "workday", "icims", "paycom", "workable", "jazzhr", "paylocity", "rippling",
                "clearcompany", "bamboohr", "adp", "ukg", "linkedin", "indeed", "wellfound", "successfactors", "taleo"):
        assert ats in names, ats


# ---------------------------------------------------------------- page assessment

def test_assess_states():
    q = quirks.for_url("https://example.com/apply")
    assert forms.assess({"text": "Verify you are human", "fields": [], "url": "x"}, q)[2] == "bot_check"
    assert forms.assess({"widgets": ["cf-turnstile"], "fields": [], "url": "x", "text": ""}, q)[2] == "bot_check"
    gate = {"text": "Privacy Policy. We process your data.", "fields": [], "buttons": ["Consent & Continue", "Decline & Close"], "url": "x"}
    assert forms.assess(gate, q)[:2] == ("Blocked", forms.assess(gate, q)[1]) and forms.assess(gate, q)[2] == "consent_gate"
    login = {"text": "Sign in", "fields": [{"kind": "email", "label": "Email"}], "password": True, "url": "x"}
    assert forms.assess(login, q)[2] == "login"
    li = quirks.for_url("https://www.linkedin.com/jobs/view/1")
    assert forms.assess({"text": "Sign in to apply", "fields": [], "password": True, "url": "x"}, li)[2] == "session"
    assert forms.assess({"text": "", "fields": [], "url": "x"}, q)[2] == "no_form"
    ok = {"text": "Apply", "fields": [{"kind": "text", "label": "First name"}], "url": "x", "widgets": ["g-recaptcha"]}
    assert forms.assess(ok, q) is None  # a bot check at Submit does not stop filling
    assert "yours" in forms.submit_notes(ok, q)[0]


# ---------------------------------------------------------------- planning

def test_plan_unlabeled_files_and_signature(prof):
    fields = [{"uid": "f1", "kind": "file", "label": "", "required": True},
              {"uid": "f2", "kind": "file", "label": "Upload", "context": "", "required": False},
              {"uid": "f3", "kind": "file", "label": "", "context": "Transcripts (optional)", "required": False},
              {"uid": "s", "kind": "text", "label": "Electronic signature", "required": True, "value": ""},
              {"uid": "t", "kind": "checkbox", "label": "I agree to the terms", "required": True, "value": ""},
              {"uid": "p", "kind": "pills", "label": "Will you require visa sponsorship?", "options": ["Yes", "No"], "required": True, "value": ""},
              {"uid": "c", "kind": "combobox", "label": "How did you hear about this job?", "required": False, "value": ""}]
    plan = {p["uid"]: p for p in forms.plan_fill(fields, prof.answers, {"country": "US"}, {"resume": "/r.pdf", "cover": "/c.pdf"})}
    assert plan["f1"]["value"] == "/r.pdf" and plan["f2"]["value"] == "/c.pdf" and plan["f3"]["action"] == "leave"
    assert plan["s"]["action"] == "never" and plan["t"]["action"] == "never"
    assert plan["p"]["value"] == "No" and plan["c"]["value"] == "Company website"
    order = forms.plan_fill(fields, prof.answers, {"country": "US"}, {"resume": "/r.pdf"})
    assert order[0]["action"] == "file"  # uploads first: parsers rewrite other fields
    v, reasons = forms.outcome(list(plan.values()), None)
    assert v == "Needs you" and any("signature" in r.lower() for r in reasons)


def test_outcome_flags_fields_that_did_not_take():
    plan = [{"uid": "a", "label": "Email", "action": "fill", "required": True, "result": "not kept"}]
    assert forms.outcome(plan, None)[0] == "Needs you"
    plan[0]["result"] = "ok"
    assert forms.outcome(plan, None) == ("Just Submit", [])


# ---------------------------------------------------------------- engine with a fake tab

class FakeTab:
    """Scripted pages. Records every call so tests can assert what was (not) done."""

    def __init__(self, pages):
        self.pages = list(pages)
        self.i = 0
        self.calls = []
        self.target_id = "T1"
        self.next_re = None

    def eval(self, expr, timeout=30):
        self.calls.append(("eval", expr[:60]))
        if "JSON.stringify({fields: out" in expr:
            return json.dumps(self.pages[self.i])
        if "data-cbNext" in expr or "cbNext" in expr:
            return "Next" if self.pages[self.i].get("next") else None
        if "__cbFind" in expr and "return el.value" in expr:
            return "kept"
        if "setNative" in expr:
            return "ok"
        if "location.href" in expr:
            return "https://x/apply"
        return None

    def click(self, selector):
        self.calls.append(("click", selector))
        if selector == '[data-cb-next="1"]':
            self.i += 1
        return "ok"

    def set_files(self, sel, files):
        self.calls.append(("files", sel, files))
        return True

    def goto(self, url, wait=20):
        self.calls.append(("goto", url))

    def wait_ready(self, wait=20):
        pass

    def url(self):
        return "https://x/apply"

    def mouse(self, x, y):
        self.calls.append(("mouse", x, y))

    def type_text(self, t):
        self.calls.append(("type", t))

    def press(self, k):
        self.calls.append(("press", k))


def _page(fields, **kw):
    return {"fields": fields, "frames": [], "widgets": [], "buttons": [], "text": "Apply", "url": "https://x/apply", **kw}


def test_fill_tab_multistep_to_review(prof):
    pages = [_page([{"uid": "a", "kind": "text", "label": "First name", "required": True, "value": ""}], next=True),
             _page([{"uid": "b", "kind": "email", "label": "Email", "required": True, "value": ""}], next=True),
             _page([], buttons=["Back", "Submit"])]
    tab = FakeTab(pages)
    r = engine.fill_tab(tab, {"id": "1", "url": "https://acme.wd1.myworkdayjobs.com/x", "country": "US"}, prof.answers,
                        sleep=lambda s: None)
    assert r["verdict"] == "Just Submit" and r["steps"] == 3 and r["filled"] == 2
    assert not any(c[0] == "click" and c[1] != '[data-cb-next="1"]' for c in tab.calls)


def test_fill_tab_page_that_does_not_move(prof):
    p = _page([{"uid": "a", "kind": "text", "label": "First name", "required": True, "value": ""}], next=True)
    tab = FakeTab([p, p])
    tab.click = lambda sel: "ok"  # the click does not change the page
    r = engine.fill_tab(tab, {"id": "1", "url": "https://acme.wd1.myworkdayjobs.com/x"}, prof.answers, sleep=lambda s: None)
    assert r["verdict"] == "Needs you" and "did not move" in r["reasons"][0]


def test_fill_tab_opens_form_iframe(prof):
    tab = FakeTab([_page([], frames=["https://boards.greenhouse.io/embed/job_app?for=acme&token=9"]),
                   _page([{"uid": "a", "kind": "text", "label": "First name", "required": True, "value": ""}])])
    orig_goto = tab.goto

    def goto(url, wait=20):
        orig_goto(url)
        tab.i = 1
    tab.goto = goto
    r = engine.fill_tab(tab, {"id": "1", "url": "https://acme.com/careers?gh_jid=9"}, prof.answers, sleep=lambda s: None)
    assert ("goto", "https://boards.greenhouse.io/embed/job_app?for=acme&token=9") in tab.calls
    assert r["verdict"] == "Just Submit"


def test_fill_one_non_online_route_makes_no_tab(prof):
    class NoBrowser:
        def new_tab(self, *a):
            raise AssertionError("no tab for an email route")
    r = engine.fill_one(NoBrowser(), {"id": "7", "company": "Shop", "title": "Clerk", "url": "mailto:jobs@example.com"}, prof.answers)
    assert r["verdict"] == "Needs you" and r["route"] == "email" and "fill kit 7" in r["reasons"][0]


def test_fill_combo_no_match_escapes(prof):
    tab = FakeTab([])
    tab.eval = lambda expr, timeout=30: "ok" if "activeElement" in expr else [{"text": "Alpha", "x": 1, "y": 2}]
    r = engine.fill_combo(tab, {"uid": "c", "value": "Zulu", "searchable": True}, sleep=lambda s: None)
    assert r == "no-option" and ("press", "Escape") in tab.calls and ("type", "Zulu") in tab.calls


def test_fill_combo_never_types_when_focus_is_elsewhere(prof):
    """Live lesson: a dropdown that did not take focus let the search text land in the field before it."""
    tab = FakeTab([])
    tab.eval = lambda expr, timeout=30: "not-focused" if "activeElement" in expr else [{"text": "Alpha", "x": 1, "y": 2}]
    r = engine.fill_combo(tab, {"uid": "c", "value": "Zulu", "searchable": True}, sleep=lambda s: None)
    assert r == "no-option" and not any(c[0] == "type" for c in tab.calls)


# ---------------------------------------------------------------- accounts and the password vault

class Rec:
    def __init__(self, store=None):
        self.store = store if store is not None else {}
        self.calls = []

    def __call__(self, args, stdin=None, env=None):
        self.calls.append((args, stdin))
        ok = subprocess.CompletedProcess(args, 0, "", "")
        if args[:2] == ["bw", "create"]:
            import base64
            item = json.loads(base64.b64decode(stdin))
            self.store[item["name"]] = item["login"]["password"]
            return ok
        if args[:3] == ["bw", "get", "password"]:
            v = self.store.get(args[3])
            return subprocess.CompletedProcess(args, 0 if v else 1, v or "", "Not found.")
        if args == ["security", "-i"]:
            import shlex
            for line in stdin.splitlines():  # one command a line, like the real tool
                w = shlex.split(line)
                assert w[0] == "add-generic-password" and "-w" not in w
                self.store[w[w.index("-s") + 1]] = bytes.fromhex(w[w.index("-X") + 1]).decode()
            return ok
        if args[:2] == ["security", "find-generic-password"]:
            v = self.store.get(args[args.index("-s") + 1])
            return subprocess.CompletedProcess(args, 0 if v else 44, (v + "\n") if v else "", "")
        if args[:3] == ["op", "item", "create"]:
            tpl = json.load(open(args[args.index("--template") + 1]))
            self.store[tpl["title"]] = next(f["value"] for f in tpl["fields"] if f["id"] == "password")
            return ok
        if args[:3] == ["op", "item", "get"]:
            v = self.store.get(args[3])
            return subprocess.CompletedProcess(args, 0 if v else 1, v or "", "")
        if args[0] == "secret-tool":
            if args[1] == "store":
                self.store[args[-1]] = stdin
                return ok
            v = self.store.get(args[-1])
            return subprocess.CompletedProcess(args, 0 if v else 1, v or "", "")
        return subprocess.CompletedProcess(args, 1, "", "unknown")


@pytest.mark.parametrize("backend", ["bitwarden", "keychain", "1password", "secret-tool"])
def test_vault_create_verify_and_reuse(backend):
    rec = Rec()
    s = vault.Store(backend, rec)
    pw = s.create("callback-workday-acme", "me@example.com", "https://acme.wd1.myworkdayjobs.com")
    assert len(pw) >= 16 and re.search(r"[A-Z]", pw) and re.search(r"[a-z]", pw) and re.search(r"\d", pw)
    assert s.create("callback-workday-acme") == pw  # reused, not regenerated
    assert not any(pw in " ".join(a) or pw.encode().hex() in " ".join(a) for a, _ in rec.calls)  # never on the command line


def test_keychain_reads_what_older_versions_saved():
    assert vault.Store("keychain", Rec({"callback-workday-café 2": "Old-Pw-1!"})).get("callback-workday-café 2") == "Old-Pw-1!"


@pytest.mark.parametrize("name", ["callback-workday-café-zürich", "My site (work); $(whoami) `id` 'x' | rm -rf", "-w"])
def test_keychain_names_stay_names(name):
    rec = Rec()
    vault.Store("keychain", rec).set(name, "Aa1!aaaa")
    assert rec.store == {name: "Aa1!aaaa"}


@pytest.mark.parametrize("name", ['a" -A -s "b', "a\ndelete-generic-password -s b", "a\\", "a\rb", "a\x00b", "", "x" * 4000])
def test_keychain_refuses_names_that_could_add_a_command(name):
    rec = Rec()
    with pytest.raises(vault.SecretError) as e:
        vault.Store("keychain", rec).set(name, "Aa1!aaaa")
    assert rec.calls == [] and "Aa1!aaaa" not in str(e.value)


@pytest.mark.parametrize("value", ["", "pässword1!", "two\nlines"])
def test_keychain_refuses_what_it_cannot_give_back(value):
    rec = Rec()
    with pytest.raises(vault.SecretError):
        vault.Store("keychain", rec).set("n", value)
    assert rec.calls == []


def test_keychain_that_did_not_keep_it_is_an_error():
    """`security -i` can end with 0 although the command inside it failed."""
    def deaf(args, stdin=None, env=None):
        return subprocess.CompletedProcess(args, 0 if args[1] == "-i" else 44, "", "")
    with pytest.raises(vault.SecretError, match="did not keep"):
        vault.Store("keychain", deaf).set("n", "Aa1!aaaa")


def test_vault_errors_hide_the_value():
    def bad(args, stdin=None, env=None):
        return subprocess.CompletedProcess(args, 1, "", f"failed with {stdin}")
    s = vault.Store("command", bad)
    import os
    os.environ["CALLBACK_SECRET_CMD"] = "mytool"
    try:
        with pytest.raises(vault.SecretError) as e:
            s.set("n", "TopSecret123!")
        assert "TopSecret123" not in str(e.value)
    finally:
        del os.environ["CALLBACK_SECRET_CMD"]


def test_vault_store_for(monkeypatch):
    monkeypatch.setattr(vault, "available", lambda: ["keychain"])
    assert vault.store_for({"secrets": {"password_manager": "Apple Keychain"}}).backend == "keychain"
    with pytest.raises(vault.SecretError, match="no command-line tool"):
        vault.store_for({"secrets": {"password_manager": "1Password"}})
    assert vault.store_for({}).backend == "keychain"
    monkeypatch.setattr(vault, "available", lambda: [])
    with pytest.raises(vault.SecretError, match="No password manager"):
        vault.store_for({})
    assert vault.secret_name("Workday", "Acme Corp, Inc.") == "callback-workday-acme-corp-inc"


def test_account_consent_rules():
    assert not accounts.consent_for({}, "workday", "Acme")
    assert accounts.consent_for({"accounts": {"consent": "per_family", "families": ["Workday"]}}, "workday", "Acme")
    assert not accounts.consent_for({"accounts": {"consent": "per_account", "families": ["workday"]}}, "workday", "Acme")
    assert accounts.consent_for({"accounts": {"consent": "per_account", "employers": ["Acme"]}}, "workday", "acme")
    assert not accounts.consent_for({"accounts": {"consent": "no", "employers": ["Acme"]}}, "workday", "Acme")


# ---------------------------------------------------------------- progress log

def test_progress_latest_lost_and_md(tmp_path):
    p = Progress(tmp_path / "_fill")
    p.record({"id": "1", "company": "A", "title": "T", "verdict": "Needs you", "reasons": ["x"], "tab": "T1", "value": "secret"})
    p.record({"id": "1", "company": "A", "title": "T", "verdict": "Just Submit", "reasons": [], "tab": "T2"})
    p.record({"id": "2", "company": "B", "title": "T", "verdict": "Blocked", "reasons": ["posting closed: gone"], "tab": "T3"})
    p.record({"id": "3", "company": "C", "title": "T", "verdict": "Blocked", "reasons": ["bot check"], "tab": "T4"})
    assert p.latest()["1"]["tab"] == "T2" and "value" not in p.latest()["1"]
    assert [e["id"] for e in p.lost({"T2"})] == ["3"]  # closed postings are not refilled
    p.mark("1", "Submitted")
    assert p.latest()["1"]["verdict"] == "Submitted" and all(e["id"] != "1" for e in p.lost(set()))
    md = p.md.read_text()
    assert "| 3 | C |" in md and "refill" in md


# ---------------------------------------------------------------- routes

@pytest.mark.parametrize("item,route", [
    ({"url": "mailto:jobs@example.com"}, "email"), ({"url": "tel:+15550100"}, "phone"),
    ({"url": "https://x.com/apply"}, "online"), ({"url": "https://x.com/form.pdf"}, "paper"),
    ({"description": "Walk-ins welcome Tuesday to Friday."}, "walk_in"),
    ({"description": "Email your resume to hiring@example.org"}, "email"),
    ({"description": "Please call the store to apply"}, "phone"), ({"route": "agency"}, "agency")])
def test_pick_route(item, route):
    assert routes.pick_route(item) == route


def test_apply_sheet_needs_first_and_no_invention(prof, job):
    s = routes.apply_sheet(prof.answers, job, guidance="step_by_step")
    assert s.index("## Needs you") < s.index("## Answers")
    assert "How to use this" in s and "jordan.pike@example.com" in s
    assert "[Needs you: employer street address]" in s  # history street not in the bank: asked, not guessed
    assert "Privacy, terms, consent" in s
    assert "How to use this" not in routes.apply_sheet(prof.answers, job, guidance="just_do_it")
    plan = [{"label": "First name", "action": "fill", "value": "Jordan"}, {"label": "Why us?", "action": "leave", "why": "yours"},
            {"label": "I agree", "action": "never", "why": "yours"}]
    s2 = routes.apply_sheet(prof.answers, job, plan=plan)
    assert "First name: Jordan" in s2 and "- Why us?: yours" in s2 and "- I agree" in s2


def test_email_draft_and_eml(prof, tmp_path):
    r = tmp_path / "resume.pdf"
    r.write_bytes(b"%PDF-1.4 test")
    job = {"id": "9", "company": "Corner Hardware", "title": "Sales Associate", "url": "mailto:jobs@example.com?subject=Sales%20Associate",
           "ref": "SA-12"}
    d = routes.email_draft(prof.answers, job, files={"resume": str(r)})
    assert d["to"] == "jobs@example.com" and d["subject"] == "Sales Associate" and d["attachments"] == [str(r)]
    assert "reference SA-12" in d["body"] and "+1 303 555 0177" in d["body"]
    msg = email.message_from_bytes(routes.email_eml(d), policy=email.policy.default)
    assert msg["X-Unsent"] == "1" and [p.get_filename() for p in msg.iter_attachments()] == ["resume.pdf"]
    out = routes.write_kit(prof.answers, job, tmp_path / "apply", files={"resume": str(r)})
    assert {p.name for p in out} == {"apply-sheet.md", "email-draft.md", "email-draft.eml"}


def test_phone_walkin_paper_agency(prof):
    job = {"company": "Corner Hardware", "title": "Sales Associate", "phone": "+1 555 0100", "field": "retail"}
    call = routes.phone_script(prof.answers, job, guidance="step_by_step")
    assert "Hi, my name is Jordan Pike" in call and "Marketing Operations Specialist" in call and "How to use this" in call
    assert "[Needs you: the days and times you can work]" in call  # no availability in the bank: not invented
    kit = routes.walk_in_kit(prof.answers, job)
    assert "step up from what the staff wear" in kit and "Driver's licence, class C" in kit and "reference list" in kit
    paper = routes.paper_form_prep(prof.answers, job)
    assert "Block capitals" in paper and "Signature and date: yours" in paper and "Front Range University" in paper
    assert "Bank details" in routes.agency_checklist(prof.answers, {"company": "Temp Staffing"})


# ---------------------------------------------------------------- CLI

def _ns(*args, **kw):
    d = {"args": list(args), "max": 5, "headless": True, "yes": False, "route": None, "port": None}
    d.update(kw)
    return argparse.Namespace(**d)


def test_cli_kit_status_and_l4_gate(me, job):
    from callback.fill import cli
    from callback.profile import load
    from callback.tracker import open_tracker
    prof = load()
    tr = open_tracker(prof.answers.get("tracker"))
    row = tr.add([{**job, "url": "mailto:jobs@example.org"}])[0]
    lines = []
    assert cli.main(_ns("kit", row["id"]), out=lines.append) == 0
    assert (me / "packs" / row["id"] / "apply" / "email-draft.md").is_file()
    assert (me / "packs" / row["id"] / "apply" / "apply-sheet.md").is_file()
    lines.clear()
    assert cli.main(_ns("status"), out=lines.append) == 0 and "No fill session" in lines[0]
    lines.clear()
    assert cli.main(_ns(row["id"]), out=lines.append) == 1 and "L4" in lines[0]  # browser not granted: no tab opened
    lines.clear()
    assert cli.main(_ns("accounts"), out=lines.append) == 0 and "password manager" in lines[0]
