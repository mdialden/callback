# Callback

A job search system you link to your AI (Claude Code, Codex, Gemini, Cursor, or a Claude.ai, ChatGPT or Gemini project). It runs the whole search with you, for any kind of work, and you press Submit.

## What it does

Callback asks you about your work and your goals, builds one verified record of your experience, then searches, scores, tailors and prepares each application. It tracks everything, watches for replies and reminds you to follow up. It works for trades, healthcare and care work, retail, hospitality, warehouse and logistics, education, public sector, nonprofit, creative, office and tech roles, first jobs, career changes, newcomers to a country, shift and seasonal work, and senior roles.

You do not need a resume, a laptop or any tech experience to start. You can describe your work out loud and it writes it up. It asks how much explanation you want and talks to you at that level the whole way.

## The loop

1. **Record:** one verified list of your work, skills, tickets and facts. Nothing is ever invented.
2. **Search wide, score hard:** online boards, government job banks, employers' own sites, agencies, unions, hiring events.
3. **Prepare:** a resume and cover letter that pass an ATS check, answers to the form's questions, and the route that fits: a filled online form, a phone script, a walk-in kit, or an email.
4. **You submit.**
5. **Track and follow up:** proof of every application, replies sorted, follow-ups on time, interview prep, offer comparison.

## Start: fork or link this repo to your AI

Get your own private copy first: on GitHub press **Use this template**, then **Create a new repository**, and set it to **Private**. Your answers stay in a `me/` folder that is never committed. Then pick your tool:

| Your tool | One line |
|---|---|
| Claude Code (desktop, terminal or web) | Open your copy and say "start". The `/` commands are already in `.claude/`. Your files go in `me/`. |
| Codex CLI or Codex cloud | Open your copy and say "start". It reads `AGENTS.md`. |
| Gemini CLI or Antigravity | Open your copy and say "start". It reads `GEMINI.md`. |
| Cursor, Windsurf, Aider | Open the folder and say "start" in the agent chat. It reads `AGENTS.md`. |
| Claude.ai | Make a Project, add your repo with the GitHub integration, paste `adapters/claude-ai/PROJECT-INSTRUCTIONS.md`, say "start". Your files go in project files or an artifact. |
| ChatGPT | Make a Project, connect GitHub and pick your repo (or upload the files), paste `adapters/chatgpt/INSTRUCTIONS.md`, say "start". Your files go in project files or a canvas. |
| Gemini app | Make a Gem from `adapters/gemini/`, add the repo files, say "start". Your files go in a Google Doc or Sheet. |
| Any other chat, phone | Last resort: sign in (a free account is enough), paste `ONBOARDING.md`, and keep the state pack it prints after each block. See `adapters/plain-chat/COPY-PASTE.md`. |

Where it can write files, it saves after every step to `me/` (record, answers, policy, tracker, progress, packs with resume and cover files) and reads them back at the start of every command and session, so nothing drifts and nothing is lost.

It begins by asking how comfortable you are with tech, then shows a capability card: what it can do in your tool, every command, and which ones need your permission. Then it starts the setup interview, about 25 minutes.

## The engine (when your AI can run code)

`python3 -m callback <command>` (or `scripts/cb <command>`) does the mechanical work; the slash commands call it and fall
back to the playbooks when code cannot run. Python 3.9+, standard library only. Optional: `pip install pyyaml pytest`,
`python-jobspy` (Indeed, LinkedIn, Glassdoor), Chrome or Edge (PDFs and tab filling), `pdftotext` (PDF read-back).

| Command | Does |
|---|---|
| `init`, `doctor` | Make `me/`; check what works on this computer |
| `search`, `score` | Public job APIs and boards (polite, capped, blocked hosts never retried) -> scored, picked, tracked |
| `tailor <#>` | Resume + cover letter from your record only; claims table; PDF; ATS gate. Not "ready" unless every check passes |
| `track`, `status`, `dashboard`, `digest` | Tracker (CSV or SQLite), status tables, `me/dashboard.html`, `me/digest/<date>.md` |
| `fill` | Opens ready applications in a separate browser profile and fills them. Never presses Submit, never ticks consent boxes, stops at bot checks |
| `inbox`, `replies` | Reads job email read-only (IMAP, Gmail API or .eml files): confirmations become proof, replies sorted, login codes found |
| `notify`, `schedule`, `daily` | Your own phone or email; a daily timer (launchd, cron, Task Scheduler) with a kill switch (`schedule stop`) |
| `outreach` | Drafts by default; sends only what you approved, capped and spaced minutes apart |
| `interview`, `offer`, `network`, `pace`, `measure` | Interview sheet, offer table, network list, weekly pace, reply rates |

Tests: `python3 tests/check.py` (runs the unit tests in `tests/unit` when pytest is installed).

## Permissions

Everything beyond plain chat is opt-in, one level at a time, and can be taken back:

| Level | You give | It can |
|---|---|---|
| L0 | Nothing | Write, score, prepare; you copy and paste |
| L1 | A folder | Save your record, files and tracker |
| L2 | Web access | Search widely and research employers |
| L3 | Job email (read) | Confirm applications, catch replies, draft follow-ups |
| L4 | A separate browser profile | Fill application forms for you to submit |
| L5 | Timers and LinkedIn | Daily search, alerts, outreach from your approved list |

## What it never does

Click Submit or Send for you, accept legal terms for you, solve CAPTCHAs, invent facts, or send messages you did not approve. See `RULES.md`.

## Files

| Path | What |
|---|---|
| CLAUDE.md, AGENTS.md, GEMINI.md | The bootstrap each tool reads when the repo is opened (generated) |
| ONBOARDING.md | The single-file prompt for chats (generated: CORE.md + blocks/) |
| me/ | Your own files, made on first run by `scripts/init_me.py`; gitignored |
| .claude/ | Claude Code commands and skills (generated) |
| CORE.md | The slim core: how to talk, pinned rules, state pack, router |
| blocks/ | One script per onboarding block, asked word for word |
| RULES.md | The rails |
| COMMANDS.md | Every command and the playbook behind it |
| playbooks/ | One file per command |
| templates/ | Record, answer bank, policy, search, facts, resume, cover letter, tracker |
| packs/ | Profession and country packs (data, easy to add to) |
| adapters/ | Setup for Claude Code, ChatGPT, Gemini, Claude.ai, plain chat and other agents |
| examples/ | Synthetic people, for testing |
| scripts/ | Optional speed-ups (later phases) |
| tests/ | Repo checks |

Your own data goes in `me/` (gitignored) or wherever you choose. The repo itself never holds personal details.

## License

Code is MIT. Playbooks, templates and packs are CC BY 4.0. See LICENSE.
