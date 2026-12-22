"""Sign in with Google or Microsoft, read-only, with the person's own app registration. Standard library only.

Callback ships no client secret and no shared app: the person makes the registration in their own account, once.
- google: opens the browser, answers on http://127.0.0.1 (PKCE), scope gmail.readonly.
- microsoft: a code typed at microsoft.com/devicelogin, Graph permission Mail.Read.
The lasting sign-in (refresh token) goes to the password store. The short-lived one stays in memory.
"""
from __future__ import annotations

import base64
import hashlib
import http.server
import json
import os
import re
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser

from . import keystore

GOOGLE_AUTH = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN = "https://oauth2.googleapis.com/token"
GOOGLE_REVOKE = "https://oauth2.googleapis.com/revoke"
GOOGLE_SCOPE = "https://www.googleapis.com/auth/gmail.readonly"
MS_BASE = "https://login.microsoftonline.com"
MS_SCOPE = "https://graph.microsoft.com/Mail.Read offline_access"
_live: dict = {}  # provider -> (token, good until); memory only


class SignInError(RuntimeError):
    pass


def _post(url: str, form: dict, opener=None) -> dict:
    req = urllib.request.Request(url, data=urllib.parse.urlencode(form).encode(), method="POST",
                                 headers={"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"})
    try:
        with (opener or urllib.request.urlopen)(req, timeout=30) as r:
            return json.loads(r.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as e:
        try:
            got = json.loads(e.read().decode("utf-8", "replace"))
            return got if isinstance(got, dict) and got.get("error") else {"error": f"http {e.code}"}
        except ValueError:
            return {"error": f"http {e.code}"}
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise SignInError("Could not reach the sign-in service. Check the internet connection and try again.") from e


def _tenant(st: dict) -> str:
    t = str(st.get("tenant") or "common")
    return t if re.fullmatch(r"[A-Za-z0-9.-]{1,100}", t) else "common"


def check_client(provider: str, client_id: str) -> bool:
    if provider == "google":
        return bool(re.fullmatch(r"[\w-]+\.apps\.googleusercontent\.com", client_id or ""))
    return bool(re.fullmatch(r"[0-9a-fA-F]{8}(-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}", client_id or ""))


def access_token(provider: str, st: dict, opener=None) -> str:
    """A fresh short-lived token from the saved sign-in."""
    tok, until = _live.get(provider, ("", 0))
    if tok and time.time() < until:
        return tok
    refresh = keystore.get("CALLBACK_OAUTH_REFRESH")
    if not (refresh and st.get("client_id")):
        raise SignInError("Callback has no sign-in for this mailbox. Run: callback connect email")
    form = {"client_id": st["client_id"], "grant_type": "refresh_token", "refresh_token": refresh}
    if provider == "google":
        sec = keystore.get("CALLBACK_OAUTH_CLIENT_SECRET")
        got = _post(GOOGLE_TOKEN, {**form, **({"client_secret": sec} if sec else {})}, opener)
    else:
        got = _post(f"{MS_BASE}/{_tenant(st)}/oauth2/v2.0/token", {**form, "scope": MS_SCOPE}, opener)
    if not got.get("access_token"):
        raise SignInError("The email sign-in has ended (this happens after a password change, or after months without use). "
                          "Sign in again: callback connect email")
    if got.get("refresh_token") and got["refresh_token"] != refresh:
        try:
            keystore.put("CALLBACK_OAUTH_REFRESH", got["refresh_token"])  # Microsoft gives a new one each time
        except keystore.StoreError:
            pass  # the old one still works for now
    return _keep(provider, got)


def _keep(provider: str, got: dict) -> str:
    _live[provider] = (got["access_token"], time.time() + int(got.get("expires_in") or 3600) - 120)
    return got["access_token"]


# ---------------------------------------------------------------- Microsoft: a code typed in the browser

def microsoft_start(client_id: str, tenant: str = "common", opener=None) -> dict:
    got = _post(f"{MS_BASE}/{_tenant({'tenant': tenant})}/oauth2/v2.0/devicecode", {"client_id": client_id, "scope": MS_SCOPE}, opener)
    if not got.get("device_code"):
        raise SignInError(f"Microsoft did not accept that application ID ({str(got.get('error'))[:60]}). Check that it was copied whole, "
                          "and that 'Allow public client flows' is on.")
    keystore.put("CALLBACK_OAUTH_PENDING", json.dumps({"code": got["device_code"], "until": time.time() + int(got.get("expires_in") or 900),
                                                       "interval": int(got.get("interval") or 5), "client_id": client_id, "tenant": tenant}))
    return {"user_code": str(got.get("user_code")), "url": str(got.get("verification_uri") or "https://microsoft.com/devicelogin"),
            "minutes": int(got.get("expires_in") or 900) // 60}


def microsoft_finish(wait: float = 60, opener=None, sleep=time.sleep) -> str:
    """'done', or 'waiting' when the person has not typed the code yet. Safe to call again."""
    try:
        p = json.loads(keystore.get("CALLBACK_OAUTH_PENDING") or "")
    except ValueError:
        raise SignInError("No sign-in is open. Start it again: callback connect email") from None
    end, gap = time.time() + wait, p["interval"]
    while True:
        if time.time() > p["until"]:
            keystore.drop("CALLBACK_OAUTH_PENDING")
            raise SignInError("The code ran out (it lasts 15 minutes). Start again: callback connect email")
        got = _post(f"{MS_BASE}/{_tenant(p)}/oauth2/v2.0/token", {"grant_type": "urn:ietf:params:oauth:grant-type:device_code",
                                                                  "client_id": p["client_id"], "device_code": p["code"]}, opener)
        if got.get("access_token"):
            if not got.get("refresh_token"):
                raise SignInError("Microsoft gave no lasting sign-in, so a timer could not use it. Check the permissions of the registration.")
            keystore.put("CALLBACK_OAUTH_REFRESH", got["refresh_token"])
            keystore.drop("CALLBACK_OAUTH_PENDING")
            _keep("microsoft", got)
            return "done"
        err = got.get("error")
        if err == "slow_down":
            gap += 5
        elif err != "authorization_pending":
            keystore.drop("CALLBACK_OAUTH_PENDING")
            raise SignInError("The sign-in was refused on Microsoft's page." if err == "authorization_declined"
                              else f"Microsoft ended the sign-in ({str(err)[:60]}). Start again: callback connect email")
        if time.time() + gap > end:
            return "waiting"
        sleep(gap)


# ---------------------------------------------------------------- Google: the browser answers to this computer

def google_sign_in(client_id: str, address: str = "", wait: float = 300, opener=None, open_browser=webbrowser.open, say=print) -> None:
    verifier = secrets.token_urlsafe(64)
    state = secrets.token_urlsafe(24)
    seen: dict = {}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            q = {k: v[0] for k, v in urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).items()}
            ok = secrets.compare_digest(q.get("state", ""), state)
            if ok:
                seen.update(q)
            page = (b"<p>Done. You can close this tab and go back to the chat.</p>" if ok and q.get("code") else b"<p>Nothing was connected.</p>")
            self.send_response(200 if ok else 400)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(page)

        def log_message(self, *a):  # the address holds the one-time code: never log it
            pass

    srv = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    srv.timeout = 1
    back = f"http://127.0.0.1:{srv.server_port}"
    url = GOOGLE_AUTH + "?" + urllib.parse.urlencode({
        "client_id": client_id, "redirect_uri": back, "response_type": "code", "scope": GOOGLE_SCOPE, "access_type": "offline",
        "prompt": "consent", "state": state, "code_challenge_method": "S256", **({"login_hint": address} if address else {}),
        "code_challenge": base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()})
    try:
        if not open_browser(url):
            say("Open this page in the browser on this computer:\n" + url)
        end = time.time() + wait
        while not seen and time.time() < end:
            srv.handle_request()
    finally:
        srv.server_close()
    if not seen.get("code"):
        raise SignInError("The sign-in was refused on Google's page." if seen else "Nobody finished the sign-in in time. Start again when you are ready.")
    sec = keystore.get("CALLBACK_OAUTH_CLIENT_SECRET")
    got = _post(GOOGLE_TOKEN, {"client_id": client_id, "code": seen["code"], "code_verifier": verifier, "redirect_uri": back,
                               "grant_type": "authorization_code", **({"client_secret": sec} if sec else {})}, opener)
    if not (got.get("access_token") and got.get("refresh_token")):
        raise SignInError(f"Google did not finish the sign-in ({str(got.get('error'))[:60]}). Check the client ID and client secret.")
    if GOOGLE_SCOPE not in str(got.get("scope") or GOOGLE_SCOPE):
        raise SignInError("The box that lets Callback read mail was not ticked on Google's page. Start again and tick it.")
    keystore.put("CALLBACK_OAUTH_REFRESH", got["refresh_token"])
    _keep("google", got)


def forget(provider: str, opener=None) -> None:
    """Tell Google that the sign-in is over. Microsoft has no such call for one app; the entry is removed here either way."""
    _live.pop(provider, None)
    tok = keystore.get("CALLBACK_OAUTH_REFRESH") if not os.environ.get("CALLBACK_OAUTH_REFRESH") else None
    if provider == "google" and tok:
        try:
            _post(GOOGLE_REVOKE, {"token": tok}, opener)
        except SignInError:
            pass
