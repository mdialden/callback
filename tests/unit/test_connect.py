"""callback connect: providers, hidden secrets, the password store, sign-ins, AI tools. No network, no real password store."""
import json
import subprocess

import pytest

from callback import aitools, cli, connect, hidden, inbox, keystore, notify, oauth, paths

PW = "abcd efgh ijkl mnop"


@pytest.fixture
def store(monkeypatch):
    kept = {}
    monkeypatch.setattr(keystore, "_backend", lambda: ("test store", kept.get, kept.__setitem__, lambda n: kept.pop(n, None) is not None))
    for k in keystore.EMAIL + keystore.ALERTS + ("CALLBACK_IMAP_USER", "CALLBACK_IMAP_HOST", "CALLBACK_IMAP_PORT", "CALLBACK_GMAIL_TOKEN"):
        monkeypatch.delenv(k, raising=False)
    oauth._live.clear()
    return kept


@pytest.fixture
def box():
    from datetime import datetime, timezone
    from fake_imap import FakeImap, mail
    s = FakeImap([mail("HR <hr@oakridge.example>", "Thank you for applying", "We received your application.", datetime.now(timezone.utc), "a")])
    yield s
    s.shutdown()
    s.server_close()


@pytest.mark.parametrize("address,key", [("a" + "@gmail.com", "gmail"), ("a" + "@hotmail.co.uk", "outlook"), ("a" + "@yahoo.ca", "yahoo"), ("a" + "@me.com", "apple"), ("a" + "@pm.me", "proton")])
def test_provider_from_the_address_without_network(address, key):
    assert connect.provider(address, run=lambda *a, **k: pytest.fail("network"))["key"] == key


def test_provider_of_an_own_domain_sends_only_the_domain():
    seen = []

    def run(cmd, **k):
        seen.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, "x.example mail exchanger = 1 aspmx.l.google.com.", "")
    assert connect.provider("dana@x.example", run=run)["key"] == "google-work"
    assert "dana" not in str(seen)


def test_first_route_works_on_the_timer_and_outlook_never_offers_an_app_password():
    for a in ("a" + "@gmail.com", "a" + "@outlook.com", "a" + "@yahoo.com", "a" + "@me.com"):
        r = connect.routes(a, connect.provider(a))
        assert r[0]["timer"] and r[0]["steps"] and r[0]["command"].startswith("callback connect email")
    assert "app-password" not in [r["route"] for r in connect.routes("a" + "@live.com", connect.provider("a" + "@live.com"))]


def test_store_keeps_long_and_odd_values(store):
    for v in ("x" * 5000, "p\u00e4ss w\"\\$", "+2:trick", "b64:trick"):
        keystore.put("CALLBACK_OAUTH_REFRESH", v)
        assert keystore.get("CALLBACK_OAUTH_REFRESH") == v
    assert keystore.drop("CALLBACK_OAUTH_REFRESH") and not store


def test_mac_store_never_puts_the_value_on_the_command_line(monkeypatch):
    calls, kept = [], {}

    def run(cmd, input=None, **k):
        calls.append(cmd)
        if cmd[1] == "-i":
            kept["v"] = bytes.fromhex(input.split("-X ")[1].split()[0]).decode()
        return subprocess.CompletedProcess(cmd, 0, kept.get("v", "") + "\n", "")
    monkeypatch.setattr(keystore.subprocess, "run", run)
    keystore._mac_put("CALLBACK_IMAP_PASSWORD", "geheim123")
    assert "geheim123" not in str(calls) and b"geheim123".hex() not in str(calls)


def test_no_store_is_said_plainly_and_nothing_is_written(me):
    with pytest.raises(connect.ConnectError, match="no safe place|password store"):
        connect.email_app_password("a" + "@gmail.com", ask=lambda *a: pytest.fail("asked although it cannot be kept"))
    assert not (me / "connect.json").exists()


def test_connect_with_a_real_sign_in_leaves_no_secret_behind(me, store, box, capsys):
    p = {"key": "gmail", "host": "127.0.0.1"}
    said = connect.email_app_password("dana.example@example.com", "127.0.0.1", box.port, ask=lambda *a: PW, p=p)
    assert "Connected" in said and store["CALLBACK_IMAP_PASSWORD"] == PW.replace(" ", "")
    everything = said + capsys.readouterr().out + "".join(f.read_text(errors="ignore") for f in me.rglob("*") if f.is_file())
    assert PW not in everything and PW.replace(" ", "") not in everything
    assert any(x.startswith(b"EXAMINE") for x in box.log) and not any(x.split(b" ")[0] in (b"SELECT", b"STORE", b"APPEND", b"COPY", b"EXPUNGE") for x in box.log)
    assert "Works" in connect.finish()
    assert cli.main(["inbox", "--sweep"]) == 0 and inbox.last_read()["messages"] == 1
    assert connect.state()["email"]["works_on_timer"]
    assert connect.remove("all") and not store and "email" not in connect.load()


def test_wrong_password_and_normal_password_are_not_saved(me, store, box):
    p = {"key": "gmail", "host": "127.0.0.1"}
    with pytest.raises(connect.ConnectError, match="did not accept"):
        connect.email_app_password("dana.example@example.com", "127.0.0.1", box.port, ask=lambda *a: "zzzzzzzzzzzzzzzz", p=p)
    n = len(box.log)
    with pytest.raises(connect.ConnectError, match="does not look like"):
        connect.email_app_password("dana.example@example.com", "127.0.0.1", box.port, ask=lambda *a: "MyDog2019!", p=p)
    assert len(box.log) == n and not store and not (me / "connect.json").exists()


def test_a_no_to_email_is_respected(me, store, capsys):
    from callback import yamledit
    yamledit.update(me / "answers.yaml", {("permissions", "L3"): "no"})
    assert cli.main(["connect", "email", "a" + "@gmail.com"]) == 1 and "said no" in capsys.readouterr().out


def test_no_window_gives_the_command_for_the_persons_own_terminal(me, store, monkeypatch, capsys):
    def none(*a):
        raise hidden.NoScreen("no window can be opened from here")
    monkeypatch.setattr(hidden, "ask", none)
    assert cli.main(["connect", "email", "a" + "@gmail.com", "--route", "app-password"]) == 1
    assert "--here" in capsys.readouterr().out


def test_hidden_window_keeps_words_out_of_scripts(monkeypatch):
    seen = []

    def run(cmd, **k):
        seen.append((cmd, k))
        return subprocess.CompletedProcess(cmd, 0, "Vsecret\n", "")
    monkeypatch.setattr(hidden.platform, "system", lambda: "Darwin")
    assert hidden.ask("T", 'x" & do shell script "id', run=run) == "secret"
    assert "do shell script" not in seen[0][0][2]
    monkeypatch.setattr(hidden.platform, "system", lambda: "Windows")
    assert hidden.ask("T", "'; calc", run=run) == "secret" and "calc" not in str(seen[1][0])


def test_microsoft_code_flow(me, store, monkeypatch):
    answers = [{"device_code": "DC", "user_code": "ABCD", "verification_uri": "https://microsoft.com/devicelogin", "expires_in": 900, "interval": 1},
               {"error": "authorization_pending"}, {"access_token": "AT", "refresh_token": "RT", "expires_in": 3600}, {"access_token": "AT2", "refresh_token": "RT2"}]
    monkeypatch.setattr(oauth, "_post", lambda *a, **k: answers.pop(0))
    said = connect.email_microsoft("a" + "@outlook.com", "0" * 8 + "-0000-0000-0000-" + "0" * 12)
    assert "ABCD" in said and "DC" not in said
    assert "waiting" in connect.finish(wait=0, reader=lambda d: [])
    assert "Connected" in connect.finish(wait=5, reader=lambda d: [1])
    assert store["CALLBACK_OAUTH_REFRESH"] == "RT" and "CALLBACK_OAUTH_PENDING" not in store
    oauth._live.clear()
    assert oauth.access_token("microsoft", connect.load()["email"]) == "AT2" and store["CALLBACK_OAUTH_REFRESH"] == "RT2"


def test_google_sign_in_checks_state_and_uses_pkce(me, store, monkeypatch):
    import threading
    import urllib.error
    import urllib.parse
    import urllib.request
    sent = {}
    monkeypatch.setattr(oauth, "_post", lambda url, form, opener=None: sent.update(form) or {"access_token": "A", "refresh_token": "R"})

    def browser(url):
        q = {k: v[0] for k, v in urllib.parse.parse_qs(urllib.parse.urlparse(url).query).items()}
        assert q["scope"].endswith("gmail.readonly") and q["code_challenge_method"] == "S256"

        def go():
            try:
                urllib.request.urlopen(q["redirect_uri"] + "/?code=EVIL&state=wrong")
            except urllib.error.HTTPError:
                pass
            urllib.request.urlopen(q["redirect_uri"] + "/?" + urllib.parse.urlencode({"code": "C", "state": q["state"]})).read()
        threading.Thread(target=go, daemon=True).start()
        return True
    oauth.google_sign_in("x.apps.googleusercontent.com", open_browser=browser, wait=10)
    assert sent["code"] == "C" and sent["code_verifier"] and store["CALLBACK_OAUTH_REFRESH"] == "R"


def test_phone_alert_topic_is_shown_only_in_the_window(me, store, capsys):
    shown = []
    said = connect.alerts("phone", tell=lambda t, x: shown.append(x) or True, send=lambda c: {"ntfy": True})
    topic = store["CALLBACK_NTFY_TOPIC"]
    assert topic in shown[0] and topic not in said + capsys.readouterr().out + (me / "connect.json").read_text()


def test_desktop_alert_words_are_arguments(monkeypatch):
    seen = []
    monkeypatch.setattr(notify.platform, "system", lambda: "Darwin")
    notify.desktop('a" & x', "b", run=lambda c, **k: seen.append(c) or subprocess.CompletedProcess(c, 0))
    assert '" & x' not in seen[0][2]


# ---------------------------------------------------------------- other AI tools

@pytest.fixture
def home(tmp_path, monkeypatch):
    h = tmp_path / "home"
    monkeypatch.setattr(aitools, "_home", lambda: h)
    monkeypatch.setattr(aitools.platform, "system", lambda: "Linux")
    monkeypatch.delenv("CODEX_HOME", raising=False)
    return h


@pytest.mark.parametrize("tool,name,old", [
    ("claude-desktop", ".config/Claude/claude_desktop_config.json", '{\n    "theme": "dark",\n    "mcpServers": {"other": {"command": "x"}}\n}'),
    ("gemini", ".gemini/settings.json", '{"a": [1, 2]}'), ("cursor", ".cursor/mcp.json", ""),
    ("codex", ".codex/config.toml", '# mine\nmodel = "m"\n\n[mcp_servers.other]\ncommand = "x"\n')])
def test_add_and_remove_keep_everything_else(home, tool, name, old):
    f = home / name
    f.parent.mkdir(parents=True)
    if old:
        f.write_text(old)
    assert not aitools.has(tool)
    aitools.change(tool)
    aitools.change(tool)  # twice is once
    text = f.read_text()
    assert aitools.has(tool) and aitools.points_here(tool) and str(paths.ROOT) in text.replace("\\\\", "\\")  # JSON and TOML double a backslash
    if tool == "codex":
        assert text.startswith(old.rstrip()) and text.count("[mcp_servers.callback]") == 1
    elif old:
        assert {k: v for k, v in json.loads(text).items() if k != "mcpServers"} == {k: v for k, v in json.loads(old).items() if k != "mcpServers"}
        assert list(f.parent.glob("*.before-callback-*"))
    aitools.change(tool, remove=True)
    assert not aitools.has(tool)
    if tool == "codex":
        assert f.read_text().strip() == old.strip()


def test_an_unclear_file_is_not_touched(home):
    f = home / ".gemini/settings.json"
    f.parent.mkdir(parents=True)
    f.write_text("{ // my note\n}")
    with pytest.raises(aitools.ToolFileError):
        aitools.change("gemini")
    assert f.read_text() == "{ // my note\n}" and len(list(f.parent.iterdir())) == 1


def test_connect_ai_shows_first(me, home, capsys):
    (home / ".cursor").mkdir(parents=True)
    assert cli.main(["connect", "ai", "cursor"]) == 0
    assert "Nothing was changed yet" in capsys.readouterr().out and not (home / ".cursor/mcp.json").exists()


def test_a_published_server_names_the_provider():
    import io
    xml = b'<incomingServer type="imap"><hostname>imap.mail.me.com</hostname></incomingServer>'
    p = connect.provider("a@new.example", run=lambda *a, **k: subprocess.CompletedProcess(a, 0, "", ""), opener=lambda *a, **k: io.BytesIO(xml))
    assert p["key"] == "apple"
