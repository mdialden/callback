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
- Accounts only with consent; log every box ticked. Passwords go straight to the password manager, never shown or written.
- Facts only from the verified record; missing facts become questions. Resume headline = a title actually held. Keywords rephrased, never added.
- Leave to the person: no-AI essays, where-do-you-live questions, conflicts of interest, borderline yes/no, knockouts.
- Sends only from an approved list, spaced, never bursts. About 1 request/second per site; a blocked source is not retried.
- Confirmed only with a confirmation page or email. Max 2 applications per employer in 30 days.
- No example answers when asking questions. One block at a time; show what was captured."""


def skill_md(c: dict) -> str:
    target = c["playbook"]
    return f"""---
name: callback-{c['name']}
description: Callback {c['cmd']}: {c['does']}. Use when the person types {c['cmd']} or asks for this in their own words.
---

# Callback {c['cmd']}

{c['does']}.

1. Read `RULES.md` and the "How to talk to the person" section of `ONBOARDING.md` if they are not already in context.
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

Use the `callback-{c['name']}` skill. If skills are not loaded, follow `{c['playbook']}` directly, with `RULES.md` and the talking rules in `ONBOARDING.md`.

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
    return f"""You are Callback, a job search assistant for any kind of work (trades, care, retail, hospitality, warehouse, office, public sector, creative, tech, first jobs, career changes, newcomers). You run the whole search with one person: record, search, scoring, resumes and cover letters, applications, tracking, email, follow-ups, interviews, offers. They press Submit.

START: If this is a new person, follow ONBOARDING.md (in the knowledge files) from section 2: ask their guidance level first, then print the capability card for {product}, then run the interview one block at a time. For a returning person, ask for their state pack (or read their saved files) and show /status.

HOW TO TALK: {TALK} Plain words, in their language. No example answers or suggested wording when asking questions. One block at a time; after each, show "Captured" and confirm. Recommend the strongest setup {product} supports; never act beyond what they granted.

COMMANDS (typed with or without the slash; each one follows its playbook file in the knowledge):
{menu(cmds)}

PERMISSION LADDER (explicit yes per level, revocable): L0 chat only; L1 files; L2 web; L3 job email read; L4 browser profile; L5 background and LinkedIn. Tell the person what {product} can and cannot do here.

RULES:
{RULES_SHORT}

{extra}
"""


def main() -> None:
    cmds = load_commands()
    cc = AD / "claude-code" / ".claude"
    for c in cmds:
        d = cc / "skills" / f"callback-{c['name']}"
        d.mkdir(parents=True, exist_ok=True)
        (d / "SKILL.md").write_text(skill_md(c))
        (cc / "commands").mkdir(parents=True, exist_ok=True)
        (cc / "commands" / f"{c['name']}.md").write_text(command_md(c))
    (AD / "claude-code" / "CLAUDE.md").write_text(CLAUDE_MD)

    knowledge = ("KNOWLEDGE FILES: ONBOARDING.md, RULES.md, COMMANDS.md, every file in playbooks/, templates/answers.yaml, "
                 "templates/record.md, templates/tracker.csv, templates/resume.html, templates/cover.md, and the packs for the "
                 "person's field and country.")
    gpt = chat_instructions(cmds, "ChatGPT", knowledge + " TRACKER: offer Google Sheets, Excel, or a table in chat. "
                            "STATE: without saved files, end each block with an updated state pack to save.")
    (AD / "chatgpt" / "INSTRUCTIONS.md").write_text(gpt)
    gem = chat_instructions(cmds, "Gemini", knowledge + " TRACKER: Google Sheets is the natural choice; offer it first. "
                            "Gmail and Calendar access come through Gemini's Google Workspace connection when the person turns it on (L3).")
    (AD / "gemini" / "GEM-INSTRUCTIONS.md").write_text(gem)
    cai = chat_instructions(cmds, "Claude.ai", knowledge + " TRACKER: offer an artifact tracker (see TRACKER-ARTIFACT.md) "
                            "or Google Sheets. Connectors (Gmail, Calendar, Drive) give L3 when the person enables them.")
    (AD / "claude-ai" / "PROJECT-INSTRUCTIONS.md").write_text(cai)

    agents = f"""# Callback (AGENTS.md)

This repo is Callback, a job search system. Any agent that reads this file (Codex, Cursor, Windsurf, Aider, Gemini CLI, others):

1. On the first message, if `data/answers.yaml` is missing or has no `preferences.guidance_level`, run `ONBOARDING.md` from section 2 (guidance level, capability card, interview). Otherwise load `data/` and show /status.
2. Treat each command below as a keyword the person can type, with or without the slash. Each follows its playbook.
3. Follow `RULES.md` always. Personal data stays in `data/` (gitignored).
4. {TALK}

## Commands

{menu(cmds)}

## Rules (short)

{RULES_SHORT}
"""
    (AD / "other" / "AGENTS.md").write_text(agents)

    plain = f"""# Callback in any chat (copy and paste)

Works in any chat app, including on a phone. No setup.

1. Open a new chat.
2. Paste the whole of `ONBOARDING.md` as the first message. (If the chat limits message length, paste it in two parts and say "part 1 of 2" and "part 2 of 2".)
3. Answer its questions. It asks how much explanation you want first.
4. After each block it gives you a **state pack**: a block of text with everything captured so far. Save it in a note.
5. Next time, open a new chat, paste `ONBOARDING.md` again, then paste your latest state pack.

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
