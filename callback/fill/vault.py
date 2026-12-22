"""Password-manager hook for job-site accounts. A password is generated, saved to the person's manager and read
back to check it, in one step. It is never printed, logged or written to a file; only its name is kept.

Backends (answers.yaml `secrets.password_manager`, or the first one found):
    bitwarden   `bw` CLI, needs an unlocked session (BW_SESSION)
    1password   `op` CLI, signed in
    keychain    macOS `security`
    secret-tool Linux libsecret
    command     your own helper: CALLBACK_SECRET_CMD="mytool" called as `mytool set|get|has <name>` (value on stdin/stdout)
"""
from __future__ import annotations

import base64
import json
import os
import secrets as _rand  # stdlib
import shutil
import string
import subprocess
import tempfile
from pathlib import Path

SERVICE = "callback"
BACKENDS = ("bitwarden", "1password", "keychain", "secret-tool", "command")
ALIASES = {"bw": "bitwarden", "bitwarden": "bitwarden", "1password": "1password", "op": "1password", "1pass": "1password",
           "keychain": "keychain", "apple keychain": "keychain", "macos keychain": "keychain",
           "secret-tool": "secret-tool", "gnome keyring": "secret-tool", "libsecret": "secret-tool", "command": "command"}


class SecretError(Exception):
    pass


def generate(length: int = 20) -> str:
    """A password most job sites accept: upper, lower, digit and one symbol."""
    alphabet = string.ascii_letters + string.digits
    while True:
        core = "".join(_rand.choice(alphabet) for _ in range(length - 2))
        pw = core + _rand.choice("!#%+-=") + _rand.choice(string.digits)
        if any(c.islower() for c in pw) and any(c.isupper() for c in pw):
            return pw


def secret_name(ats: str, employer: str) -> str:
    slug = "".join(c if c.isalnum() else "-" for c in (employer or "site").lower()).strip("-")
    while "--" in slug:
        slug = slug.replace("--", "-")
    return f"callback-{(ats or 'site').lower()}-{slug}"[:80]


def _run(args: list[str], stdin: str | None = None, env: dict | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(args, input=stdin, capture_output=True, text=True, timeout=60, env=env)


class Store:
    """One backend. `runner` is injectable for tests (same signature as subprocess.run wrapper above)."""

    def __init__(self, backend: str, runner=_run, vault: str | None = None):
        self.backend = backend
        self.run = runner
        self.vault = vault

    # -- public
    def has(self, name: str) -> bool:
        try:
            return bool(self.get(name))
        except SecretError:
            return False

    def get(self, name: str) -> str:
        b = self.backend
        if b == "bitwarden":
            r = self.run(["bw", "get", "password", name])
        elif b == "1password":
            r = self.run(["op", "item", "get", name, "--fields", "label=password", "--reveal"] + (["--vault", self.vault] if self.vault else []))
        elif b == "keychain":
            r = self.run(["security", "find-generic-password", "-s", name, "-a", SERVICE, "-w"])
        elif b == "secret-tool":
            r = self.run(["secret-tool", "lookup", "service", SERVICE, "name", name])
        else:
            r = self.run(_cmd() + ["get", name])
        if r.returncode != 0 or not r.stdout.strip():
            raise SecretError(f"{name} is not in {b}")
        return r.stdout.rstrip("\n")

    def set(self, name: str, value: str, username: str = "", url: str = "") -> None:
        b = self.backend
        if b == "bitwarden":
            item = {"type": 1, "name": name, "notes": "Saved by Callback for a job application account.",
                    "login": {"username": username, "password": value, "uris": [{"uri": url}] if url else []}}
            enc = base64.b64encode(json.dumps(item).encode()).decode()
            r = self.run(["bw", "create", "item"], stdin=enc)
        elif b == "1password":
            tpl = {"title": name, "category": "LOGIN", "fields": [
                {"id": "username", "type": "STRING", "purpose": "USERNAME", "label": "username", "value": username},
                {"id": "password", "type": "CONCEALED", "purpose": "PASSWORD", "label": "password", "value": value}],
                   "urls": [{"href": url}] if url else []}
            fd, tmp = tempfile.mkstemp(suffix=".json")
            try:
                os.fchmod(fd, 0o600)
                with os.fdopen(fd, "w") as f:
                    json.dump(tpl, f)
                r = self.run(["op", "item", "create", "--template", tmp] + (["--vault", self.vault] if self.vault else []))
            finally:
                Path(tmp).unlink(missing_ok=True)
        elif b == "keychain":
            r = self.run(["security", "-i"], stdin=_keychain_line(name, value))
            if r.returncode == 0 and self._read_back(name) != value:  # in this mode `security` can fail and still end with 0
                raise SecretError(f"the macOS Keychain did not keep {name}. If the Mac is locked, unlock it and try again")
        elif b == "secret-tool":
            r = self.run(["secret-tool", "store", "--label", name, "service", SERVICE, "name", name], stdin=value)
        else:
            r = self.run(_cmd() + ["set", name], stdin=value + "\n")
        if r.returncode != 0:
            raise SecretError(f"could not save {name} to {b}: " + _scrub(r.stderr, value))

    def _read_back(self, name: str) -> str:
        try:
            return self.get(name)
        except SecretError:
            return ""

    def create(self, name: str, username: str = "", url: str = "") -> str:
        """Generate, save and verify a new password. Returns the password for the filler only; never print it."""
        if self.has(name):
            return self.get(name)
        pw = generate()
        self.set(name, pw, username, url)
        if self.get(name) != pw:
            raise SecretError(f"{name} did not read back the same from {self.backend}; nothing was filled")
        return pw


def _keychain_line(name: str, value: str) -> str:
    """The one line `security -i` reads from its input, so that the password (as hex) is never in the list of running programs.
    The name goes in double quotes; characters that could end them, or start a second command, are refused."""
    if not name or any(c in '"\\' or ord(c) < 32 or 127 <= ord(c) < 160 or c in "\u2028\u2029" for c in name):
        raise SecretError("this name cannot be used in the macOS Keychain: leave out quotes, backslashes and line breaks")
    if not value or not (value.isascii() and value.isprintable()):  # `security` gives other characters back as hex
        raise SecretError(f"the password for {name} has characters the macOS Keychain tool does not give back as they are")
    line = f'add-generic-password -U -s "{name}" -a {SERVICE} -l "{name}" -X {value.encode().hex()}\n'
    if len(line.encode()) > 4000:  # it reads 4096 bytes at a time: the rest would count as a second command
        raise SecretError(f"the name or password for {name[:40]} is too long for the macOS Keychain tool")
    return line


def _cmd() -> list[str]:
    c = os.environ.get("CALLBACK_SECRET_CMD", "").strip()
    if not c:
        raise SecretError("CALLBACK_SECRET_CMD is not set")
    return c.split()


def _scrub(text: str, value: str) -> str:
    return (text or "").replace(value, "***").replace(value.encode().hex(), "***")[:200]


def available() -> list[str]:
    out = []
    if shutil.which("bw"):
        out.append("bitwarden")
    if shutil.which("op"):
        out.append("1password")
    if shutil.which("security"):
        out.append("keychain")
    if shutil.which("secret-tool"):
        out.append("secret-tool")
    if os.environ.get("CALLBACK_SECRET_CMD"):
        out.append("command")
    return out


def store_for(answers: dict, runner=_run) -> Store:
    """The person's chosen manager if its CLI is here, else the first available. Raises with a plain next step."""
    cfg = answers.get("secrets") or {}
    want = ALIASES.get(str(cfg.get("password_manager") or "").strip().lower())
    have = available()
    if want and want in have:
        return Store(want, runner, cfg.get("vault"))
    if want and want not in have:
        raise SecretError(f"Your password manager ({want}) has no command-line tool here. Install its CLI and sign in, "
                          f"or create the account yourself and save the password there.")
    if have:
        return Store(have[0], runner, cfg.get("vault"))
    raise SecretError("No password manager found. Callback only creates accounts when it can save the password straight "
                      "to one (Bitwarden, 1Password, Keychain, or CALLBACK_SECRET_CMD).")
