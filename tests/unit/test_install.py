"""The installers and uninstall. The real installs run on clean machines in .github/workflows/install.yml."""
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from callback import install, paths, uninstall

ROOT = Path(__file__).resolve().parents[2]
unix = pytest.mark.skipif(os.name == "nt", reason="sh")


@pytest.fixture
def copy(tmp_path):
    """Callback's files without .engine: a person who has just unpacked the folder."""
    d = tmp_path / "my callback"
    shutil.copytree(ROOT, d, ignore=shutil.ignore_patterns(".git", ".engine", "me", "__pycache__", "tests", ".pytest_cache", "node_modules"))
    return d


def sh(*args, cwd, home, **env):
    return subprocess.run(["sh", *map(str, args)], cwd=cwd, capture_output=True, text=True, timeout=60,
                          env={"HOME": str(home), "PATH": "/usr/bin:/bin:/usr/sbin:/sbin", **env})


@unix
def test_scripts_parse():
    for f in ("install.sh", "scripts/cb"):
        assert subprocess.run(["sh", "-n", str(ROOT / f)]).returncode == 0
    (ROOT / "install.ps1").read_text(encoding="ascii")  # Windows PowerShell 5.1 misreads anything else


def test_both_installers_pin_the_same_tools():
    a, b = (ROOT / "install.sh").read_text(), (ROOT / "install.ps1").read_text()
    for rx in (r'UV_?VERSION\s*=\s*"([\d.]+)"', r'PY_?VERSION\s*=\s*"(?:cpython-)?([\d.]+)'):
        assert re.search(rx, a, re.I).group(1) == re.search(rx, b, re.I).group(1)
    lock = (ROOT / "scripts" / "requirements.lock").read_text()
    names = re.findall(r"^([a-z0-9-]+)==", lock, re.M)
    assert {"python-jobspy", "playwright", "pyyaml", "pypdf"} <= set(names)
    assert lock.count("--hash=sha256:") >= len(names)
    assert not re.search(r"(^|[^\w/])(python3|/usr/bin/python)\s", re.sub(r"^\s*#.*$", "", a, flags=re.M)), "the Mac's own Python opens a dialog"


@unix
def test_before_install_everything_points_to_the_installer(copy, tmp_path):
    r = sh("scripts/cb", "next", "--json", cwd=copy, home=tmp_path)
    j = json.loads(r.stdout)
    assert r.returncode == 0 and j["action"]["command"] == "sh install.sh" and j["stage"]["key"] == "install"
    assert sh("scripts/cb", "daily", cwd=copy, home=tmp_path).returncode == 3
    r = sh("scripts/session-start.cmd", cwd=copy, home=tmp_path)
    assert r.returncode == 0 and "install.sh" in r.stdout and not r.stderr
    assert not (copy / ".engine").exists() and not (copy / "me").exists(), "asking changes nothing"


@unix
def test_half_an_install_asks_for_repair(copy, tmp_path):
    (copy / ".engine").mkdir()
    assert "repair" in sh("scripts/cb", "next", cwd=copy, home=tmp_path).stdout


@unix
def test_installer_refuses_a_folder_with_other_files_and_a_bad_download(copy, tmp_path):
    lone = tmp_path / "dl" / "install.sh"
    lone.parent.mkdir()
    shutil.copy(ROOT / "install.sh", lone)
    full = tmp_path / "callback"
    full.mkdir()
    (full / "letter.txt").write_text("mine")
    r = sh(lone, "--no-guide", cwd=tmp_path, home=tmp_path)
    assert r.returncode == 1 and "already has other files" in r.stdout and [p.name for p in full.iterdir()] == ["letter.txt"]
    bad = tmp_path / "bad.tar.gz"
    bad.write_text("<html>not found</html>")
    r = sh(lone, "--no-guide", "--dir", tmp_path / "new", cwd=tmp_path, home=tmp_path, CALLBACK_ARCHIVE_URL=bad.as_uri())
    assert r.returncode == 1 and "The download was damaged" in r.stdout and "carries on" in r.stdout
    assert not (tmp_path / "new" / ".engine" / "tmp" / "lock").exists() and not (tmp_path / ".local").exists()


@unix
def test_a_download_with_a_wrong_checksum_is_thrown_away(copy, tmp_path):
    fake = tmp_path / "bin"
    fake.mkdir()
    (fake / "curl").write_text('#!/bin/sh\nwhile [ $# -gt 0 ]; do [ "$1" = -o ] && echo tampered >"$2"; shift; done\n')
    (fake / "curl").chmod(0o755)
    r = sh("install.sh", "--no-guide", cwd=copy, home=tmp_path, PATH=f"{fake}:/usr/bin:/bin:/usr/sbin:/sbin")
    if "free space" in r.stdout or "Alpine" in r.stdout:
        pytest.skip(r.stdout)
    assert r.returncode == 1 and "did not match its checksum" in r.stdout and not list((copy / ".engine" / "uv").iterdir())


@pytest.fixture
def installed(copy, tmp_path, monkeypatch):
    """A folder that looks installed in download mode, with the person's own files and a file of theirs next to it."""
    eng = copy / ".engine"
    (eng / "venv").mkdir(parents=True)
    files = [str(p.relative_to(copy)) for p in copy.rglob("*") if p.is_file() and ".engine" not in p.parts]
    (eng / "source-files.txt").write_text("\n".join(files + ["../outside.txt", "/etc/hosts", "me/record.md"]))
    (tmp_path / "outside.txt").write_text("keep")
    (copy / "me").mkdir()
    (copy / "me" / "record.md").write_text("mine")
    (copy / "my notes.txt").write_text("mine")
    shim = tmp_path / ".local" / "bin" / "callback"
    shim.parent.mkdir(parents=True)
    shim.write_text(f"#!/bin/sh\n# {install.MARK}\nroot='{copy}'\n")
    prof = tmp_path / ".zshrc"
    prof.write_text(f"alias a=b\n\n{install.BEGIN}\nexport PATH=x\n{install.END}\nalias c=d\n")
    (eng / "install.json").write_text(json.dumps({"root": str(copy), "mode": "download", "shim": str(shim), "profiles": [str(prof)]}))
    monkeypatch.setattr(paths, "ROOT", copy)
    monkeypatch.setattr(paths, "ENGINE", eng)
    monkeypatch.setattr(install.paths, "ENGINE", eng)
    monkeypatch.setenv("CALLBACK_ME", str(copy / "me"))
    monkeypatch.setattr(uninstall.schedule, "health", lambda *a, **k: {"mine": False})
    here = os.getcwd()
    yield copy, shim, prof
    os.chdir(here)


@unix
def test_uninstall_takes_only_what_was_installed(installed, tmp_path):
    root, shim, prof = installed
    said = uninstall.run()
    assert sorted(p.name for p in root.iterdir()) == ["me", "my notes.txt"]
    assert not shim.exists() and prof.read_text() == "alias a=b\nalias c=d\n"
    assert (tmp_path / "outside.txt").exists() and (root / "me" / "record.md").read_text() == "mine"
    assert any("still here" in s for s in said)


@unix
def test_uninstall_leaves_another_copys_command(installed):
    root, shim, prof = installed
    shim.write_text(f"#!/bin/sh\n# {install.MARK}\nroot='/somewhere/else'\n")
    uninstall.run(delete_me=True)
    assert shim.exists() and install.BEGIN in prof.read_text() and not (root / "me").exists()


@unix
def test_uninstall_asks_first(installed, capsys):
    from callback import cli
    assert cli.main(["uninstall"]) == 1
    assert "Nothing was removed" in capsys.readouterr().out and (installed[0] / ".engine").exists()


def test_checks_see_a_moved_folder(installed):
    root = installed[0]
    (root / ".engine" / "install.json").write_text(json.dumps({"root": "/old/place", "mode": "download"}))
    assert not install.check_python().ok
