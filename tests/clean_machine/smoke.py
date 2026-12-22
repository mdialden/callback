#!/usr/bin/env python3
"""A whole first day on a clean computer: install, three questions, a search, the timer, a second install, uninstall.

    python tests/clean_machine/smoke.py checkout     # the installer inside a copy of this repo
    python tests/clean_machine/smoke.py download     # the one-line install, from an archive served on this computer

The openings come from a small careers page served here, so a job site's bad day cannot fail the test. Everything else is
real: the downloads, the private Python, the timer service and its run. Installs into a temporary folder; the command,
PATH line and timer go where they always go, so run it on a throwaway machine or with a temporary HOME.
"""
from __future__ import annotations

import http.server
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WIN = os.name == "nt"
JOBS = [("Warehouse Associate", "a1"), ("Forklift Operator", "a2"), ("Payroll Accountant", "a3")]
START = time.time()
if WIN:  # the console there cannot print every character of a log
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def say(text: str) -> None:
    print(f"[{time.time() - START:5.0f}s] {text}", flush=True)


def need(ok, text: str) -> None:
    if not ok:
        say(f"FAILED: {text}")
        raise SystemExit(1)
    say(f"ok: {text}")


class Site(http.server.BaseHTTPRequestHandler):
    www: Path

    def do_GET(self):  # noqa: N802
        base = f"http://{self.headers['Host']}"
        name = self.path.strip("/")
        file = self.www / name if name else None
        if file and file.is_file():
            body, kind = file.read_bytes(), "application/octet-stream"
        else:
            posts = [{"@context": "https://schema.org", "@type": "JobPosting", "title": t, "url": f"{base}/jobs/{i}",
                      "datePosted": time.strftime("%Y-%m-%d"), "employmentType": "FULL_TIME",
                      "hiringOrganization": {"@type": "Organization", "name": "Fixture Foods"},
                      "jobLocation": {"@type": "Place", "address": {"@type": "PostalAddress", "addressLocality": "Columbus",
                                                                    "addressRegion": "OH", "addressCountry": "US"}},
                      "description": f"{t} in our Columbus warehouse. Forklift, pallet jack, inventory."} for t, i in JOBS]
            one = [p for p in posts if name.endswith(p["url"].rsplit("/", 1)[-1])] or posts
            links = "".join(f'<a href="{p["url"]}">{p["title"]}</a>' for p in posts)
            body = f'<html><body>{links}<script type="application/ld+json">{json.dumps(one)}</script></body></html>'.encode()
            kind = "text/html; charset=utf-8"
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


def files() -> list[str]:
    r = subprocess.run(["git", "ls-files", "-co", "--exclude-standard"], cwd=ROOT, capture_output=True, text=True, check=True)
    return [f for f in r.stdout.splitlines() if (ROOT / f).is_file()]


def run(args: list[str], cwd: Path, env: dict, timeout: int = 1200) -> subprocess.CompletedProcess:
    r = subprocess.run(args, cwd=cwd, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
                       stdin=subprocess.DEVNULL)
    print("\n".join("    " + line for line in (r.stdout + r.stderr).strip().splitlines()[-30:]), flush=True)
    return r


def main() -> int:
    mode = sys.argv[1] if len(sys.argv) > 1 else "checkout"
    timer = "--no-timer" not in sys.argv
    box = Path(tempfile.mkdtemp(prefix="callback clean "))  # a space in the path, as many real folders have
    Site.www = box / "www"
    Site.www.mkdir()
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Site)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    site = f"http://127.0.0.1:{server.server_port}"
    env = {k: v for k, v in os.environ.items() if not k.startswith(("CALLBACK_ME", "PYTHON", "UV_", "VIRTUAL_ENV"))} | {"CI": "true"}
    home = box / "callback"
    if mode == "download":
        with tarfile.open(Site.www / "main.tar.gz", "w:gz") as t, zipfile.ZipFile(Site.www / "main.zip", "w") as z:
            for f in files():
                t.add(ROOT / f, "callback-main/" + f)
                z.write(ROOT / f, "callback-main/" + f)
        shutil.copy(ROOT / ("install.ps1" if WIN else "install.sh"), Site.www)
        env |= {"CALLBACK_HOME": str(home), "CALLBACK_ARCHIVE_URL": f"{site}/main.{'zip' if WIN else 'tar.gz'}"}
        # exactly the way the README line does it
        installer = (["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", f"irm {site}/install.ps1 | iex"] if WIN
                     else ["sh", "-c", f"curl -fsSL {site}/install.sh | sh"])
        where = box
    else:
        for f in files():
            (home / f).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(ROOT / f, home / f)
        installer = (["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", "install.ps1", "-NoGuide"] if WIN
                     else ["sh", "install.sh", "--no-guide"])
        where = home
    cb = [str(home / "scripts" / "cb.cmd")] if WIN else ["sh", str(home / "scripts" / "cb")]

    def callback(*args: str, timeout: int = 1200) -> subprocess.CompletedProcess:
        say("callback " + " ".join(args))
        return run(cb + list(args), home, env, timeout)

    def step() -> dict:
        r = subprocess.run(cb + ["next", "--json"], cwd=home, env=env, capture_output=True, text=True, encoding="utf-8")
        return json.loads(r.stdout)

    def state(key: str) -> str:
        return next(s["state"] for s in step()["stages"] if s["key"] == key)

    try:
        if mode == "checkout" and not WIN:
            need(step()["stage"]["key"] == "install", "before the install, next says install")
        say(f"install ({mode})")
        need(run(installer, where, env).returncode == 0 and (home / ".engine" / "install.json").is_file(), "installed")
        need(step()["stage"]["key"] == "essentials", "next asks the three questions")
        r = callback("essentials", "--work", "warehouse associate; forklift operator", "--place", "Columbus, Ohio", "--mode", "onsite")
        need(r.returncode == 0, "the three answers are saved")
        s = home / "me" / "search.yaml"
        text = s.read_text(encoding="utf-8")
        need(text.count("employer_sites: []") == 1, "search.yaml has the employer list")
        s.write_text(text.replace("employer_sites: []", f'employer_sites: [{{employer: "Fixture Foods", url: "{site}/careers"}}]'), encoding="utf-8")
        need(step()["stage"]["key"] == "first_search", "next asks for the first search")
        need(callback("daily").returncode == 0, "the daily search ran")
        raw = [json.loads(f.read_text(encoding="utf-8")) for f in (home / "me" / "runs").glob("*/raw.json")][0]
        need({"Warehouse Associate", "Forklift Operator"} <= {j["title"] for j in raw}, "both fitting jobs were found")
        need(not any("Accountant" in j["title"] for j in raw), "the job that does not fit was left out")
        got = step()
        need(state("first_search") == "done" and got["stage"]["key"] == "timer", "next offers the timer")

        if timer:
            need(callback("schedule", "install", "--yes").returncode == 0, "the timer is installed")
            for _ in range(240):  # asked often on purpose: next must not lose its place while the timer's search is saving files
                got = step()
                if not any(x["key"] == "timer" and x["state"] == "running" for x in got["stages"]):
                    break
                time.sleep(2)
            say(f"next says: {got.get('problem')} " + ", ".join(f"{x['key']} {x['state']}" for x in got["stages"]))
            callback("schedule", "status")
            need(state("timer") == "done", "the computer's own timer ran a search")
            need(callback("schedule", "remove").returncode == 0 and state("timer") != "done", "the timer is removed, and next sees that")

        (home / "me" / "record.md").write_text("my own words", encoding="utf-8")
        t = time.time()
        need(run(installer, where, env).returncode == 0, f"a second install works ({time.time() - t:.0f}s)")
        need((home / "me" / "record.md").read_text(encoding="utf-8") == "my own words", "the person's files were kept")
        need(callback("repair", "--offline").returncode == 0, "repair finds nothing wrong")
        if timer:
            need(state("timer") == "now", "repair did not put back the timer the person removed")
        need(callback("uninstall").returncode == 1 and (home / ".engine").is_dir(), "uninstall asks first")
        need(callback("uninstall", "--yes").returncode == 0, "uninstalled")
        for _ in range(30):
            if not (home / ".engine").exists() and not (mode == "download" and (home / "scripts").exists()):
                break
            time.sleep(1)
        need(not (home / ".engine").exists(), "the private Python is gone")
        need((home / "me" / "record.md").is_file(), "the person's files are still there")
        need((home / "callback").exists() == (mode == "checkout"), "only downloaded files were removed")
        need((home / "scripts").exists() == (mode == "checkout"), "no script is left behind")
        if not WIN:
            need(not (Path(env["HOME"]) / ".local" / "bin" / "callback").exists(), "the callback command is gone")
        say("everything passed")
        return 0
    finally:
        server.shutdown()
        log = home / ".engine" / "install.log"
        if log.is_file():
            print("---- install.log\n" + "\n".join(log.read_text(encoding="utf-8", errors="replace").splitlines()[-60:]))
            log = home / "me" / "runs" / "schedule.log"
            if log.is_file():
                print("---- schedule.log\n" + log.read_text(encoding="utf-8", errors="replace")[-3000:])


if __name__ == "__main__":
    sys.exit(main())
