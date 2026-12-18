"""The person's own AI, run headless, for the few jobs that need writing (live form questions).

Callback never calls an AI service itself. It runs the command-line tool of the harness the person already
uses (Claude Code, Codex, Gemini CLI) with no tools, or a command they name. With none of those, the work is
written to a file for the agent in the current session to answer (agent mode).

Settings (environment first, then answers.yaml `preferences`):
    CALLBACK_AI        claude | codex | gemini | agent | off      (preferences.ai_cli)
                       unset: the first of claude, codex, gemini found on PATH, else agent
    CALLBACK_AI_CMD    a full command; the prompt goes to its stdin (preferences.ai_cmd)
    CALLBACK_AI_MODEL  passed as --model / -m when set (preferences.ai_model)
    CALLBACK_AI_TIMEOUT seconds per call (default 120)

    name = ai.choose(answers)            # "claude" | ... | "agent" | "off"
    text = ai.ask(prompt, answers)       # raises AIError on failure
    data = ai.json_in(text)              # the first JSON object in the reply
"""
from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess

KNOWN = ("claude", "codex", "gemini")


class AIError(Exception):
    pass


def _pref(answers: dict | None, key: str) -> str:
    return str(((answers or {}).get("preferences") or {}).get(key) or "").strip()


def choose(answers: dict | None = None, which=shutil.which) -> str:
    """Which AI to use: a named CLI, 'custom' (CALLBACK_AI_CMD), 'agent' (in-session) or 'off'."""
    if os.environ.get("CALLBACK_AI_CMD") or _pref(answers, "ai_cmd"):
        return "custom"
    want = (os.environ.get("CALLBACK_AI") or _pref(answers, "ai_cli")).lower()
    if want in ("off", "no", "none", "false"):
        return "off"
    if want == "agent":
        return "agent"
    if want in KNOWN:
        return want if which(want) else "agent"
    for name in KNOWN:
        if which(name):
            return name
    return "agent"


def command(name: str, prompt: str, answers: dict | None = None) -> tuple[list[str], str | None]:
    """(argv, stdin) for one call. The prompt goes on stdin where the tool reads it, else as the argument."""
    model = os.environ.get("CALLBACK_AI_MODEL") or _pref(answers, "ai_model")
    if name == "custom":
        argv = shlex.split(os.environ.get("CALLBACK_AI_CMD") or _pref(answers, "ai_cmd"))
        return argv, prompt
    if name == "claude":
        argv = ["claude", "-p", "--output-format", "json", "--setting-sources", "", "--strict-mcp-config",
                "--no-session-persistence", "--tools", ""]
        if model:
            argv += ["--model", model]
        return argv, prompt
    if name == "codex":
        argv = ["codex", "exec", "--skip-git-repo-check", "--sandbox", "read-only"]
        if model:
            argv += ["-m", model]
        return argv + ["-"], prompt
    if name == "gemini":
        argv = ["gemini"]
        if model:
            argv += ["-m", model]
        return argv + ["-p", prompt], None
    raise AIError(f"no command for {name}")


def unwrap(name: str, stdout: str) -> str:
    """The model's text from the tool's output (Claude Code's JSON envelope carries it in `result`)."""
    if name == "claude":
        try:
            env = json.loads(stdout)
        except ValueError:
            return stdout
        if isinstance(env, dict) and env.get("is_error"):
            raise AIError(str(env.get("result") or "the AI returned an error")[:300])
        if isinstance(env, dict) and "result" in env:
            return str(env.get("result") or "")
    return stdout


def ask(prompt: str, answers: dict | None = None, name: str | None = None, timeout: float | None = None,
        run=subprocess.run) -> str:
    name = name or choose(answers)
    if name in ("agent", "off"):
        raise AIError(f"no headless AI here ({name})")
    argv, stdin = command(name, prompt, answers)
    timeout = timeout or float(os.environ.get("CALLBACK_AI_TIMEOUT") or 120)
    try:
        p = run(argv, input=stdin, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise AIError(f"{name}: {type(e).__name__}") from e
    if p.returncode != 0:
        raise AIError(f"{name} exited {p.returncode}: {(p.stderr or p.stdout or '')[-300:]}")
    return unwrap(name, p.stdout or "")


def json_in(text: str) -> dict:
    """The first JSON object in a reply (models sometimes wrap it in prose or a code fence)."""
    t = (text or "").strip()
    try:
        v = json.loads(t)
        if isinstance(v, dict):
            return v
    except ValueError:
        pass
    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", t, re.S)
    if m:
        try:
            return json.loads(m.group(1))
        except ValueError:
            pass
    start = t.find("{")
    while start >= 0:
        depth = 0
        for i in range(start, len(t)):
            depth += {"{": 1, "}": -1}.get(t[i], 0)
            if depth == 0:
                try:
                    return json.loads(t[start:i + 1])
                except ValueError:
                    break
        start = t.find("{", start + 1)
    return {}
