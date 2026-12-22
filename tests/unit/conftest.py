import shutil
import socket
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
FIX = Path(__file__).parent / "fixtures"


def free_port() -> int:
    """A port nobody uses now, so that two test runs on one computer never share a browser."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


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
