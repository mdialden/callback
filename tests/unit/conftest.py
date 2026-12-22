import contextlib
import os
import shutil
import socket
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
FIX = Path(__file__).parent / "fixtures"
os.environ["CALLBACK_SECRETS"] = "none"  # no test ever reads or writes the real password store of the person running it


@pytest.fixture(autouse=True)
def _no_real_store(monkeypatch):
    monkeypatch.setenv("CALLBACK_SECRETS", "none")
    from callback import notify
    monkeypatch.setitem(notify.SENDERS, "desktop", lambda title, text, opener=None: True)  # no real notifications from tests


def free_port() -> int:
    """A port nobody uses now, so that two test runs on one computer never share a browser."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@contextlib.contextmanager
def headless(profile, port=None):
    """A browser for one test or one file, closed at the end, also when connecting to it or the test fails."""
    from callback import fill
    from callback.fill.cdp import Browser
    port, proc = (port, fill.launch(port, profile, headless=True)) if port else fill.open_browser(None, True, profile)
    try:
        b = Browser(port)
        try:
            yield b
        finally:
            b.close()
    finally:
        if proc:
            proc.terminate()
            assert proc.poll() is not None, "the test browser is still running"


@pytest.fixture
def me(tmp_path, monkeypatch):
    """A me/ folder holding the synthetic marketing persona."""
    d = tmp_path / "me"
    d.mkdir()
    for f in ("record.md", "answers.yaml"):
        shutil.copy(ROOT / "examples" / "demo-persona-marketing" / f, d / f)
    monkeypatch.setenv("CALLBACK_ME", str(d))
    return d


@pytest.fixture
def prof(me):
    from callback.profile import load
    return load(me)


JOB = {"id": "1", "company": "Northwind Outdoor", "title": "Marketing Operations Manager",
       "url": "https://example.com/jobs/1", "country": "US",
       "description": "We need a marketing operations lead who owns HubSpot, lead routing and lead scoring, "
                      "Salesforce sync, reporting in Looker Studio. Marketo experience a plus. 5+ years."}


@pytest.fixture
def job():
    return dict(JOB)
