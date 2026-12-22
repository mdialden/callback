"""Ask the person for a secret in a place the AI cannot see: a window of the computer itself, or their own terminal.

ask(title, text) returns the typed value, None when they closed the window, and raises NoScreen when there is no way to ask.
Only Callback's own process receives the value, over a pipe. It is never printed.

CALLBACK_SCREEN (tests) names a program that stands in for every window and note, so that nothing opens on a real screen.
"""
from __future__ import annotations

import os
import platform
import shutil
import subprocess
import sys

WAIT = 600


class NoScreen(RuntimeError):
    pass


MAC = '''on run argv
  try
    set r to display dialog (item 2 of argv) with title (item 1 of argv) default answer "" with hidden answer buttons {"Cancel", "Save"} default button "Save" cancel button "Cancel" giving up after 580
    if gave up of r then return "C"
    return "V" & (text returned of r)
  on error number -128
    return "C"
  end try
end run'''

MAC_TELL = '''on run argv
  display dialog (item 2 of argv) with title (item 1 of argv) buttons {"OK"} default button "OK" giving up after 580
end run'''

# The words come from the environment, so nothing in them can be read as a command.
WINDOWS = r'''
[Console]::OutputEncoding = [Text.Encoding]::UTF8
Add-Type -AssemblyName System.Windows.Forms, System.Drawing
$f = New-Object Windows.Forms.Form; $f.Text = $env:CB_TITLE; $f.Width = 520; $f.Height = 300; $f.TopMost = $true; $f.StartPosition = 'CenterScreen'
$l = New-Object Windows.Forms.Label; $l.Text = $env:CB_TEXT; $l.SetBounds(15, 12, 475, 165); $f.Controls.Add($l)
$ok = New-Object Windows.Forms.Button; $ok.Text = 'OK'; $ok.SetBounds(300, 222, 90, 28); $ok.DialogResult = 'OK'; $f.Controls.Add($ok); $f.AcceptButton = $ok
if ($env:CB_ASK -eq '1') {
  $t = New-Object Windows.Forms.TextBox; $t.UseSystemPasswordChar = $true; $t.SetBounds(15, 185, 475, 24); $f.Controls.Add($t)
  $c = New-Object Windows.Forms.Button; $c.Text = 'Cancel'; $c.SetBounds(400, 222, 90, 28); $c.DialogResult = 'Cancel'; $f.Controls.Add($c); $f.CancelButton = $c
}
$r = $f.ShowDialog()
if ($r -eq 'OK' -and $env:CB_ASK -eq '1') { [Console]::Out.Write('V' + $t.Text) } else { [Console]::Out.Write('C') }
'''


def _env(title: str, text: str, ask: bool) -> dict:
    return {**os.environ, "CB_TITLE": title, "CB_TEXT": text, "CB_ASK": "1" if ask else "0"}


def _commands(title: str, text: str, ask: bool) -> list[tuple[list[str], dict | None, str]]:
    """(command, environment, kind) for this computer, best first."""
    osname = platform.system()
    if os.environ.get("CALLBACK_SCREEN"):
        return [([os.environ["CALLBACK_SCREEN"], "ask" if ask else "tell", title, text], None, "marked")]
    if osname == "Darwin":
        return [(["/usr/bin/osascript", "-e", MAC if ask else MAC_TELL, title, text], None, "marked")]
    if osname == "Windows":
        return [(["powershell", "-NoProfile", "-STA", "-ExecutionPolicy", "Bypass", "-Command", WINDOWS], _env(title, text, ask), "marked")]
    if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        return []
    out = []
    if shutil.which("zenity"):
        out.append((["zenity", "--entry", "--hide-text", "--title", title, "--text", text] if ask else
                    ["zenity", "--info", "--no-markup", "--title", title, "--text", text], None, "plain"))
    if shutil.which("kdialog"):
        out.append((["kdialog", "--title", title, "--password" if ask else "--msgbox", text], None, "plain"))
    return out


def ask(title: str, text: str, terminal: bool = False, run=subprocess.run) -> str | None:
    if terminal:
        if sys.stdin is None or not sys.stdin.isatty():
            raise NoScreen("this is not a terminal window of your own")
        import getpass
        print(text)
        return getpass.getpass("Paste it here (nothing will show while you type), then press Enter: ").strip() or None
    for cmd, env, kind in _commands(title, text, True):
        try:
            r = run(cmd, capture_output=True, text=True, encoding="utf-8", timeout=WAIT, env=env)
        except (OSError, subprocess.SubprocessError):
            continue
        got = (r.stdout or "").rstrip("\r\n")
        if kind == "marked":
            if r.returncode == 0 and got[:1] == "V":
                return got[1:].strip() or None
            if r.returncode == 0 and got[:1] == "C":
                return None
            continue  # no screen (a remote session, or the AI tool blocks windows)
        if r.returncode == 0:
            return got.strip() or None
        if r.returncode == 1 and not (r.stderr or "").strip().lower().count("display"):
            return None
    raise NoScreen("no window can be opened from here")


def tell(title: str, text: str, run=subprocess.run) -> bool:
    """Show something private to the person only. False when no window can be opened."""
    for cmd, env, _ in _commands(title, text, False):
        try:
            if run(cmd, capture_output=True, text=True, timeout=WAIT, env=env).returncode == 0:
                return True
        except (OSError, subprocess.SubprocessError):
            continue
    return False
