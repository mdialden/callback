"""Who closes the browser, and calls that a page leaves unanswered. The first part needs no Chrome: a small program plays it."""
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from callback import build, fill
from callback.fill import cdp

ROOT = Path(__file__).parents[2]
STAND_IN = "import sys, time, os\nopen(sys.argv[1], 'w').write(str(os.getpid()))\ntime.sleep(120)"
needs_chrome = pytest.mark.skipif(not build.find_chrome(), reason="needs Chrome")
posix = pytest.mark.skipif(os.name == "nt", reason="signals")


def alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def pid_in(f, wait=60):
    end = time.monotonic() + wait
    while time.monotonic() < end:
        if f.exists() and f.read_text():
            return int(f.read_text())
        time.sleep(0.05)
    raise AssertionError("the stand-in did not start")


def gone(pid, wait=60):
    end = time.monotonic() + wait
    while time.monotonic() < end and alive(pid):
        time.sleep(0.05)
    return not alive(pid)


@posix
def test_terminate_closes_a_headless_browser(tmp_path):
    p = fill.Tied([sys.executable, "-c", STAND_IN, str(tmp_path / "pid")])
    pid = pid_in(tmp_path / "pid")
    p.terminate()
    assert gone(pid) and p.poll() is not None


@posix
def test_no_part_of_the_browser_stays_behind(tmp_path):
    """Seen with a real Chrome: the browser had ended and one of its helpers went on, at full speed."""
    main = f"import subprocess, sys, time\nsubprocess.Popen([sys.executable, '-c', {STAND_IN!r}, {str(tmp_path / 'pid')!r}])\ntime.sleep(120)"
    p = fill.Tied([sys.executable, "-c", main])
    pid = pid_in(tmp_path / "pid")
    p.terminate()
    assert gone(pid)


@posix
@pytest.mark.parametrize("how", ["SIGKILL", "SIGINT", "SIGTERM"])
def test_a_headless_browser_ends_with_the_program_that_started_it(tmp_path, how):
    """Also when that program is killed and cannot clean up."""
    # a shell that starts a job in the background makes it ignore Ctrl+C, and that is passed on: set it back
    code = f"import signal, sys, time\nsignal.signal(signal.SIGINT, signal.default_int_handler)\nsys.path.insert(0, {str(ROOT)!r})\nfrom callback import fill\nfill.Tied([sys.executable, '-c', {STAND_IN!r}, {str(tmp_path / 'pid')!r}])\ntime.sleep(120)"
    p = subprocess.Popen([sys.executable, "-c", code], stderr=subprocess.DEVNULL)
    try:
        pid = pid_in(tmp_path / "pid")
        p.send_signal(getattr(signal, how))
        p.wait(30)
        assert gone(pid)
    finally:
        p.kill()


@posix
def test_a_visible_browser_stays_when_callback_is_killed(tmp_path):
    fake = tmp_path / "chrome"
    fake.write_text(f"#!{sys.executable}\nimport sys\nsys.argv = ['x', {str(tmp_path / 'pid')!r}]\n{STAND_IN}\n")
    fake.chmod(0o755)
    code = (f"import sys, time\nfrom pathlib import Path\nsys.path.insert(0, {str(ROOT)!r})\nfrom callback import fill\nfill.find_chrome = lambda: {str(fake)!r}\n"
            f"fill._start(Path({str(tmp_path / 'profile')!r}), 0, False)\ntime.sleep(120)")
    p = subprocess.Popen([sys.executable, "-c", code], stderr=subprocess.DEVNULL)
    pid = pid_in(tmp_path / "pid")
    try:
        p.kill()
        p.wait(30)
        time.sleep(1)
        assert alive(pid)
    finally:
        os.kill(pid, signal.SIGKILL)


def test_a_browser_that_never_opens_its_port_is_closed(tmp_path, monkeypatch):
    closed = []

    class P:
        returncode = None

        def poll(self):
            return None

        def terminate(self):
            closed.append(1)
    monkeypatch.setattr(fill, "_start", lambda *a: P())
    monkeypatch.delenv("CALLBACK_CDP_PORT", raising=False)
    with pytest.raises(RuntimeError, match="did not start"):
        fill.open_browser(None, True, tmp_path, wait=0.3)
    assert closed == [1]


# ---------------------------------------------------------------- unanswered calls

class Wire:
    """A browser that says what the test wants."""

    def __init__(self, *messages):
        self.messages, self.sent = list(messages), []

    def send(self, text):
        self.sent.append(json.loads(text))

    def recv(self, wait=30):
        if not self.messages:
            time.sleep(min(wait, 0.05))
            raise TimeoutError
        return json.dumps(self.messages.pop(0))


def wired(*messages, ours=()):
    b = cdp.Browser.__new__(cdp.Browser)
    b.ws, b.mid, b.events, b.ours = Wire(*messages), 0, [], set(ours)
    return b


def box(kind, session="s1"):
    return {"method": "Page.javascriptDialogOpening", "sessionId": session, "params": {"type": kind, "message": "Send it?"}}


@pytest.mark.parametrize("kind,ok", [("alert", True), ("beforeunload", True), ("confirm", False), ("prompt", False)])
def test_a_message_box_in_our_tab_is_closed_and_the_call_goes_on(kind, ok):
    b = wired(box(kind), {"id": 2, "result": {}}, {"id": 1, "result": {"x": 1}}, ours=["s1"])
    assert b.call("Runtime.evaluate", {}, "s1", 2) == {"x": 1}
    assert b.ws.sent[1]["method"] == "Page.handleJavaScriptDialog" and b.ws.sent[1]["params"] == {"accept": ok}


def test_the_person_s_message_box_is_left_alone():
    b = wired(box("confirm"))
    with pytest.raises(cdp.CDPError, match="message box is open"):
        b.call("Runtime.evaluate", {}, "s1", 2)
    assert len(b.ws.sent) == 1
    b = wired(box("confirm", "s2"), {"id": 1, "result": {}})  # in another tab: nothing to do with this call
    assert b.call("Runtime.evaluate", {}, "s1", 2) == {} and len(b.ws.sent) == 1


def test_a_crashed_page_is_noticed_at_once():
    t = time.monotonic()
    with pytest.raises(cdp.CDPError, match="Page crashed"):
        wired({"method": "Inspector.targetCrashed", "sessionId": "s1", "params": {}}).call("Runtime.evaluate", {}, "s1", 20)
    assert time.monotonic() - t < 5


def test_a_short_limit_is_kept_on_a_quiet_connection():
    """The socket's own half minute must not stretch a call that was given a second."""
    import socket
    a, b = socket.socketpair()
    ws = cdp.WebSocket.__new__(cdp.WebSocket)
    ws.sock, ws.buf = a, b""
    x = wired()
    x.ws = ws
    t = time.monotonic()
    with pytest.raises(cdp.CDPError, match="timed out"):
        x.call("Runtime.evaluate", {}, "s1", 1)
    assert time.monotonic() - t < 10
    a.close(), b.close()


@needs_chrome
def test_real_message_boxes(tmp_path):
    from callback.fill import tabs
    port, proc = fill.open_browser(None, True, tmp_path / "profile")
    try:
        b = cdp.Browser(port)
        tab = tabs.open_tab(b, "data:text/html,<p>hello</p>")
        assert tab.eval("alert('hello'); 'after'") == "after"
        assert tab.eval("confirm('Send the application?')") is False
        b.ours.discard(tab.session)
        tab.eval("setTimeout(() => { window.r = confirm('Yours?') }, 0); 1")
        with pytest.raises(cdp.CDPError, match="Yours"):
            for _ in range(200):
                tab.eval("1", timeout=5)
                time.sleep(0.05)
        b.close()
    finally:
        proc.terminate()
    assert proc.poll() is not None and fill.profile_port(tmp_path / "profile") is None


@posix
def test_the_pdf_browser_ends_when_callback_is_killed(tmp_path):
    """Seen in the bench: `callback apply` was killed while it made a resume, and that browser went on for half an hour."""
    fake = tmp_path / "chrome"
    fake.write_text(f"#!{sys.executable}\nimport sys\nsys.argv = ['x', {str(tmp_path / 'pid')!r}]\n{STAND_IN}\n")
    fake.chmod(0o755)
    code = (f"import sys\nfrom pathlib import Path\nsys.path.insert(0, {str(ROOT)!r})\nfrom callback import build\n"
            f"build._print_page({str(fake)!r}, Path({str(tmp_path / 'a.html')!r}), Path({str(tmp_path / 'a.pdf')!r}))")
    p = subprocess.Popen([sys.executable, "-c", code], stderr=subprocess.DEVNULL)
    try:
        pid = pid_in(tmp_path / "pid")
        p.kill()
        p.wait(30)
        assert gone(pid)
    finally:
        p.kill()
