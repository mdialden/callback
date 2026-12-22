"""Secrets live in the computer's own password store, and nowhere else.

macOS Keychain, Windows Credential Manager, Linux Secret Service (through secret-tool). A value is never put on a command
line, in a file, in a log or on the screen: it goes to the store over a pipe or a system call.

    get(name)          the environment first (for people who already set variables), then the store, then `keyring`
    put(name, value)   raises StoreError with plain words when there is no store
    drop(name)         True when something was removed
    works()            (True, "macOS Keychain") or (False, what is missing); proved by writing and reading a test entry

CALLBACK_SECRETS=none switches the store off (tests). CALLBACK_KEYCHAIN names another macOS keychain file (tests).
"""
from __future__ import annotations

import base64
import os
import platform
import re
import secrets as _random
import shutil
import subprocess

SERVICE = "callback"
WAIT = 20  # seconds; a locked store can open a dialog that nobody sees during a timer run
CHUNK = 1200  # `security -i` reads lines of about 4000 characters and Windows holds 2560 bytes, so long sign-ins are kept in pieces

# Everything Callback may ever keep. `connect --remove` and uninstall go through this list.
EMAIL = ("CALLBACK_IMAP_PASSWORD", "CALLBACK_OAUTH_REFRESH", "CALLBACK_OAUTH_CLIENT_SECRET", "CALLBACK_OAUTH_PENDING")
ALERTS = ("CALLBACK_NTFY_TOPIC", "CALLBACK_NTFY_TOKEN", "CALLBACK_SLACK_WEBHOOK", "CALLBACK_DISCORD_WEBHOOK", "CALLBACK_TELEGRAM_TOKEN",
          "CALLBACK_TELEGRAM_CHAT_ID")


class StoreError(RuntimeError):
    pass


def _off() -> bool:
    return os.environ.get("CALLBACK_SECRETS", "").lower() in ("none", "off")


def _pack(v: str) -> str:
    """Stores differ in how they show odd characters, so anything unusual travels as base64."""
    return v if re.fullmatch(r"[\x21-\x7e]+", v) and not v.startswith("b64:") else "b64:" + base64.b64encode(v.encode("utf-8")).decode()


def _unpack(v: str) -> str:
    return base64.b64decode(v[4:]).decode("utf-8") if v.startswith("b64:") else v


def _name_ok(name: str) -> str:
    if not re.fullmatch(r"[A-Z][A-Z0-9_]{2,60}", name):
        raise StoreError("not a Callback setting name")
    return name


# ---------------------------------------------------------------- macOS

def _security(args: list[str], stdin: str | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(["/usr/bin/security", *args], input=stdin, capture_output=True, text=True, timeout=WAIT)


def _chain() -> list[str]:
    k = os.environ.get("CALLBACK_KEYCHAIN")
    return [k] if k else []


def _mac_get(name: str) -> str | None:
    r = _security(["find-generic-password", "-s", SERVICE, "-a", name, "-w", *_chain()])
    return r.stdout.rstrip("\n") if r.returncode == 0 else None


def _mac_put(name: str, value: str) -> None:
    # `security -i` reads the command from its input, so the value (as hex) never shows in the list of running programs
    chain = "".join(f' "{c}"' for c in _chain())
    r = _security(["-i"], f'add-generic-password -U -s {SERVICE} -a {name} -l "Callback: {name}" -X {value.encode().hex()}{chain}\n')
    if r.returncode != 0 or _mac_get(name) != value:
        raise StoreError("the macOS Keychain did not keep it. If the Mac is locked or you are connected from far away, unlock it and try again")


def _mac_drop(name: str) -> bool:
    return _security(["delete-generic-password", "-s", SERVICE, "-a", name, *_chain()]).returncode == 0


# ---------------------------------------------------------------- Windows

def _win():
    import ctypes
    from ctypes import wintypes as w

    class Credential(ctypes.Structure):
        _fields_ = [("Flags", w.DWORD), ("Type", w.DWORD), ("TargetName", w.LPWSTR), ("Comment", w.LPWSTR), ("LastWritten", w.FILETIME),
                    ("CredentialBlobSize", w.DWORD), ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)), ("Persist", w.DWORD),
                    ("AttributeCount", w.DWORD), ("Attributes", ctypes.c_void_p), ("TargetAlias", w.LPWSTR), ("UserName", w.LPWSTR)]
    api = ctypes.WinDLL("advapi32", use_last_error=True)
    api.CredReadW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, ctypes.POINTER(ctypes.POINTER(Credential))]
    api.CredWriteW.argtypes = [ctypes.POINTER(Credential), w.DWORD]
    api.CredDeleteW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD]
    api.CredFree.argtypes = [ctypes.c_void_p]
    api.CredFree.restype = None
    for f in (api.CredReadW, api.CredWriteW, api.CredDeleteW):
        f.restype = w.BOOL
    return ctypes, Credential, api


def _win_read(target: str) -> str | None:
    ctypes, Credential, api = _win()
    p = ctypes.POINTER(Credential)()
    if not api.CredReadW(target, 1, 0, ctypes.byref(p)):
        return None
    try:
        return ctypes.string_at(p.contents.CredentialBlob, p.contents.CredentialBlobSize).decode("utf-8")
    finally:
        api.CredFree(p)


def _win_write(target: str, value: str) -> None:
    ctypes, Credential, api = _win()
    blob = value.encode("utf-8")
    buf = (ctypes.c_ubyte * len(blob)).from_buffer_copy(blob)
    c = Credential(Type=1, TargetName=target, CredentialBlobSize=len(blob), CredentialBlob=ctypes.cast(buf, ctypes.POINTER(ctypes.c_ubyte)),
                   Persist=2, UserName=SERVICE)
    if not api.CredWriteW(ctypes.byref(c), 0):
        raise StoreError(f"Windows Credential Manager said no (error {ctypes.get_last_error()})")


def _win_get(name: str) -> str | None:
    return _win_read(f"{SERVICE}/{name}")


def _win_put(name: str, value: str) -> None:
    _win_write(f"{SERVICE}/{name}", value)


def _win_drop(name: str) -> bool:
    return bool(_win()[2].CredDeleteW(f"{SERVICE}/{name}", 1, 0))


# ---------------------------------------------------------------- Linux

def _bus_env() -> dict:
    """A timer has no desktop session of its own; the person's session bus is at a fixed place."""
    env = dict(os.environ)
    if not env.get("DBUS_SESSION_BUS_ADDRESS") and hasattr(os, "getuid"):
        run = env.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
        if os.path.exists(f"{run}/bus"):
            env["DBUS_SESSION_BUS_ADDRESS"] = f"unix:path={run}/bus"
    return env


def _tool(args: list[str], stdin: str | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(["secret-tool", *args], input=stdin, capture_output=True, text=True, timeout=WAIT, env=_bus_env())


def _lin_get(name: str) -> str | None:
    r = _tool(["lookup", "service", SERVICE, "username", name])
    return r.stdout.rstrip("\n") if r.returncode == 0 and r.stdout else None


def _lin_put(name: str, value: str) -> None:
    r = _tool(["store", "--label", f"Callback: {name}", "service", SERVICE, "username", name], value)
    if r.returncode != 0:
        raise StoreError("the Linux password store (Secret Service) did not keep it: " + ((r.stderr or "").strip()[:160] or "no reason given"))


def _lin_drop(name: str) -> bool:
    had = _lin_get(name) is not None
    return had and _tool(["clear", "service", SERVICE, "username", name]).returncode == 0


# ---------------------------------------------------------------- the same four calls everywhere

def _backend():
    """(title, get, put, drop) or None."""
    if _off():
        return None
    osname = platform.system()
    if osname == "Darwin":
        return "macOS Keychain", _mac_get, _mac_put, _mac_drop
    if osname == "Windows":
        return "Windows Credential Manager", _win_get, _win_put, _win_drop
    if shutil.which("secret-tool"):
        return "Linux password store", _lin_get, _lin_put, _lin_drop
    return None


def missing() -> str:
    if _off():
        return "the password store is switched off by CALLBACK_SECRETS"
    return ("this computer has no password store that Callback can use. On Ubuntu or Debian an administrator can add it: "
            "sudo apt install libsecret-tools gnome-keyring. On Fedora: sudo dnf install libsecret gnome-keyring. Then sign in to the desktop again")


def _read(b, name: str) -> str | None:
    """One value, put together again when it was kept in pieces ("+3:" says that three more entries follow)."""
    got = b[1](_name_ok(name))
    m = re.match(r"\+(\d+):", got or "")
    if not m:
        return got
    rest = [b[1](f"{name}_P{i}") for i in range(1, int(m.group(1)) + 1)]
    return None if None in rest else got[m.end():] + "".join(rest)


def _write(b, name: str, value: str) -> None:
    _erase(b, name)
    bits = [value[i:i + CHUNK] for i in range(0, len(value), CHUNK)] or [""]
    for i, x in reversed(list(enumerate(bits))):  # the first piece last: a half-written value is never read as whole
        b[2](f"{_name_ok(name)}_P{i}" if i else _name_ok(name), x if i or (len(bits) == 1 and not x.startswith("+")) else f"+{len(bits) - 1}:{x}")


def _erase(b, name: str) -> bool:
    m = re.match(r"\+(\d+):", b[1](_name_ok(name)) or "")
    for i in range(1, int(m.group(1)) + 1 if m else 1):
        b[3](f"{name}_P{i}")
    return bool(b[3](name))


def get(name: str) -> str | None:
    v = os.environ.get(name)
    if v:
        return v
    b = _backend()
    if b:
        try:
            got = _read(b, name)
            if got:
                return _unpack(got)
        except (OSError, subprocess.SubprocessError, StoreError, ValueError):
            pass
    if _off():
        return None
    try:
        import keyring  # type: ignore
        return keyring.get_password(SERVICE, name)
    except Exception:  # noqa: BLE001
        return None


def put(name: str, value: str) -> None:
    b = _backend()
    if not b:
        raise StoreError(missing())
    try:
        _write(b, name, _pack(value))
    except (OSError, subprocess.SubprocessError) as e:
        raise StoreError(f"the {b[0]} did not answer ({type(e).__name__})") from None  # never carry the value in a trace
    if (_read(b, name) or "") != _pack(value):
        raise StoreError(f"the {b[0]} did not give back what was saved")


def drop(name: str) -> bool:
    b = _backend()
    if not b:
        return False
    try:
        return _erase(b, name)
    except (OSError, subprocess.SubprocessError):
        return False


def works() -> tuple[bool, str]:
    b = _backend()
    if not b:
        return False, missing()
    probe = "CALLBACK_TEST_" + _random.token_hex(4).upper()
    try:
        put(probe, "test-é")
        ok = get(probe) == "test-é"
    except StoreError as e:
        return False, str(e)
    finally:
        drop(probe)
    return (True, b[0]) if ok else (False, f"the {b[0]} did not give back a test entry")
