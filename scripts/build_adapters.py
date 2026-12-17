#!/usr/bin/env python3
"""Build every harness adapter from COMMANDS.md (stdlib only).

Run from the repo root:  python3 scripts/build_adapters.py
Writes adapters/claude-code/.claude/{skills,commands}, and the command menus inside
adapters/chatgpt, gemini, claude-ai, plain-chat and other. Hand-written parts live in
this file so all adapters stay in step when a command is added.
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
AD = ROOT / "adapters"


def load_commands() -> list[dict]:
    rows = []
    for line in (ROOT / "COMMANDS.md").read_text().splitlines():
        m = re.match(r"^\| (/[a-z]+) \| ([^|]+) \| ([^|]+) \| (L\d) \| (L\d) \|$", line.strip())
        if m:
            rows.append({"cmd": m.group(1), "name": m.group(1)[1:], "playbook": m.group(2).strip(),
                         "does": m.group(3).strip(), "low": m.group(4), "full": m.group(5)})
    return rows


TALK = ("Talk at the person's guidance level (answers.yaml preferences.guidance_level, with per-area "
        "overrides): step by step = plain words, explain every term, one action at a time, confirm each step; "
        "some help = brief, explain new or risky steps; just do it = terse, batch actions. "
        "\"Explain more\" or \"less detail\" changes it.")

RULES_SHORT = """- Never solve or bypass CAPTCHA, Turnstile, reCAPTCHA, bot checks or login walls; no stealth. Route around and mark Blocked.
- Never click the final Submit, Send or Accept. Never tick legal, privacy, arbitration, AI-policy, certification or e-signature boxes. Opt-ins always no.
- If asked to decide consents or opt-ins ("do what's normal"), refuse: those boxes are the person's to tick.
- "Skip for now" stays blank under needs_you; it is never a filter or dealbreaker. Never assume location.
- Accounts only with consent; log every box ticked. Passwords go straight to the password manager, never shown or written.
- Facts only from the verified record; missing facts become questions. Resume headline = a title actually held. Keywords rephrased, never added.
- Leave to the person: no-AI essays, where-do-you-live questions, conflicts of interest, borderline yes/no, knockouts.
- Sends only from an approved list, spaced, never bursts. About 1 request/second per site; a blocked source is not retried.
- Confirmed only with a confirmation page or email. Max 2 applications per employer in 30 days.
- No example answers when asking questions. One block at a time; show what was captured, then print the state pack. Never say "saved" without a pack or a real file."""


def skill_md(c: dict) -> str:
    target = c["playbook"]
    return f"""---
name: callback-{c['name']}
description: Callback {c['cmd']}: {c['does']}. Use when the person types {c['cmd']} or asks for this in their own words.
---

# Callback {c['cmd']}

{c['does']}.

1. Read `CORE.md` (talking levels, pinned rules, state pack) and `RULES.md` if they are not already in context.
2. Load the person's state: `data/` (or the folder named in `data/LOCATION`): record.md, answers.yaml, policy.yaml, search.yaml, facts.yaml, tracker.
3. Follow `{target}` step by step.
4. Permission: needs at least {c['low']}; does the most at {c['full']}. If the granted level is lower, do the minimal version and say in one line what the higher level would add.
5. {TALK}
6. End by updating the tracker and saying the next useful command.

Arguments: $ARGUMENTS
"""


def command_md(c: dict) -> str:
    return f"""---
description: Callback {c['cmd']}: {c['does']}
---

Use the `callback-{c['name']}` skill. If skills are not loaded, follow `{c['playbook']}` directly, with `CORE.md` and `RULES.md`.

$ARGUMENTS
"""


def menu(cmds: list[dict], with_files: bool = True) -> str:
    lines = []
    for c in cmds:
        lines.append(f"{c['cmd']} - {c['does']}" + (f" ({c['playbook']})" if with_files else ""))
    return "\n".join(lines)


CLAUDE_MD = """# Callback (Claude Code)

This repo is Callback, a job search system. On the first message of a session:

1. If `.claude/skills/callback-onboard/` does not exist at the repo root, copy `adapters/claude-code/.claude/` to `.claude/` (merge; never overwrite existing files). Tell the person the commands are installed; if they do not appear in the `/` menu, start a new session.
2. If `data/answers.yaml` has no `preferences.guidance_level`, run `ONBOARDING.md` from the top. Otherwise load the state in `data/` and show `/status`.

Personal data lives only in `data/` (gitignored). Follow `RULES.md` always. Commands: `COMMANDS.md`.
"""


def chat_instructions(cmds, product: str, extra: str) -> str:
    core = (ROOT / "CORE.md").read_text().strip()
    return f"""{core}

## In {product}
START: new person: run Block 0, then Block 0b (capability card for {product}), then the blocks in order from ONBOARDING.md in the knowledge files. Returning person: read their saved files or ask for their latest state pack, then /status.
{extra}
"""


def build_onboarding() -> str:
    parts = ["<!-- GENERATED by scripts/build_adapters.py from CORE.md + blocks/*.md. Edit those, not this file. -->",
             (ROOT / "CORE.md").read_text().strip(), "---", "# Block scripts"]
    for b in sorted((ROOT / "blocks").glob("*.md")):
        parts.append(b.read_text().strip())
    return "\n\n".join(parts) + "\n"


def main() -> None:
    cmds = load_commands()
    (ROOT / "ONBOARDING.md").write_text(build_onboarding())
    cc = AD / "claude-code" / ".claude"
    for c in cmds:
        d = cc / "skills" / f"callback-{c['name']}"
        d.mkdir(parents=True, exist_ok=True)
        (d / "SKILL.md").write_text(skill_md(c))
        (cc / "commands").mkdir(parents=True, exist_ok=True)
        (cc / "commands" / f"{c['name']}.md").write_text(command_md(c))
    (AD / "claude-code" / "CLAUDE.md").write_text(CLAUDE_MD)

    knowledge = ("Knowledge files: ONBOARDING.md, RULES.md, COMMANDS.md, every file in playbooks/, templates/answers.yaml, "
                 "templates/record.md, templates/tracker.csv, templates/resume.html, templates/cover.md, and the packs for the "
                 "person's field and country.")
    gpt = chat_instructions(cmds, "ChatGPT", knowledge + " Tracker: Google Sheets, Excel, or a table in chat. "
                            "No files here: print the state pack after every block.")
    (AD / "chatgpt" / "INSTRUCTIONS.md").write_text(gpt)
    gem = chat_instructions(cmds, "Gemini", knowledge + " Tracker: Google Sheets first. "
                            "Gmail and Calendar come through Google Workspace when the person turns it on (L3). Scheduled actions give /schedule (L5).")
    (AD / "gemini" / "GEM-INSTRUCTIONS.md").write_text(gem)
    cai = chat_instructions(cmds, "Claude.ai", knowledge + " Tracker: an artifact (TRACKER-ARTIFACT.md) "
                            "or Google Sheets. Connectors (Gmail, Calendar, Drive) give L3 when enabled.")
    (AD / "claude-ai" / "PROJECT-INSTRUCTIONS.md").write_text(cai)

    agents = f"""# Callback (AGENTS.md)

This repo is Callback, a job search system. Any agent that reads this file (Codex, Cursor, Windsurf, Aider, Gemini CLI, others):

1. On the first message, if `data/answers.yaml` is missing or has no `preferences.guidance_level`, run `ONBOARDING.md`: `CORE.md` rules, then Block 0, Block 0b (capability card) and the blocks in `blocks/` in order, writing `data/record.md`, `data/answers.yaml` and `data/policy.yaml` after every block. Otherwise load `data/` and show /status.
2. Treat each command below as a keyword the person can type, with or without the slash. Each follows its playbook.
3. Follow `CORE.md` (pinned rules) and `RULES.md` always. Personal data stays in `data/` (gitignored).
4. {TALK}

## Commands

{menu(cmds)}

## Rules (short)

{RULES_SHORT}
"""
    (AD / "other" / "AGENTS.md").write_text(agents)

    plain = f"""# Callback in any chat (copy and paste)

Works in Gemini, ChatGPT, Claude.ai and other chat apps, including on a phone.

## Before you start
1. **Sign in first.** A free account is enough. Without signing in, ChatGPT stops the chat after about 20 messages and everything is lost; others show ads or forget the chat.
2. Open a new chat.

## Start
3. Paste the whole of `ONBOARDING.md` as the first message. If the chat limits message length, paste it in two parts and say "part 1 of 2" and "part 2 of 2".
4. Answer its questions. It asks first how much explanation you want, then shows what it can do in that app.
5. After every block it prints a **state pack**: four boxes named `record.md`, `answers.yaml`, `policy.yaml` and `next.txt`. Copy all four into a note (Notes, Google Keep, a document, or an email to yourself). This chat does not save files; the pack is your copy.

## Continue in a new chat
6. Open a new chat (signed in), paste `ONBOARDING.md`, then paste your latest state pack and write "continue". It picks up at the block named in `next.txt`.
7. If a long chat starts asking things out of order or skipping steps, do the same: new chat, `ONBOARDING.md`, your latest pack.

## Command menu

Type any of these at the start of a message. Type /help to see this list again with what is turned on.

{menu(cmds, with_files=False)}

## Pinned rules

{RULES_SHORT}
"""
    (AD / "plain-chat" / "COPY-PASTE.md").write_text(plain)
    print(f"built adapters for {len(cmds)} commands")


if __name__ == "__main__":
    main()
