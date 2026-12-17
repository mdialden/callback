# Callback

Fork or link this repo to your AI, say "start", and it runs your whole job search with you. Any kind of work: trades, care, retail, warehouse, driving, public sector, office, tech, a first job or a new country. It works in Claude Code, Codex, Gemini CLI, Antigravity, Cursor, or a Claude.ai, ChatGPT or Gemini project. You press Submit.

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
| Claude Code | `git clone <your copy> && cd callback && claude "start"` (the `/` commands are already in `.claude/`) |
| Codex CLI | `git clone <your copy> && cd callback && codex "start"` (reads `AGENTS.md`) |
| Gemini CLI or Antigravity | `git clone <your copy> && cd callback && gemini "start"`, or open the folder in Antigravity and say "start" (reads `GEMINI.md`) |
| Cursor, Windsurf, Aider | Open your copy as a folder and say "start" in the agent chat (reads `AGENTS.md`) |
| Claude.ai | Project -> add your repo with the GitHub integration -> paste `adapters/claude-ai/PROJECT-INSTRUCTIONS.md` -> "start" |
| ChatGPT | Project -> connect GitHub and pick your repo (or upload the files) -> paste `adapters/chatgpt/INSTRUCTIONS.md` -> "start" |
| Gemini app | New Gem from `adapters/gemini/` -> add the repo files -> "start" |
| Any other chat, phone | Sign in, paste `ONBOARDING.md`, keep the state pack it prints after each block (`adapters/plain-chat/COPY-PASTE.md`) |

Where it can write files, it saves after every step to `me/` (`record.md`, `answers.yaml`, `policy.yaml`, `search.yaml`, `facts.yaml`, the tracker, progress, and a pack per role with resume and cover files). The engine reads exactly these files and reads them back at the start of every command and session, so nothing drifts and nothing is lost.

It begins by asking how comfortable you are with tech, then shows a capability card: what it can do in your tool, every command, and which ones need your permission. Then it starts the setup interview, about 25 minutes.

## The engine (when your AI can run code)

`python3 -m callback <command>` (or `scripts/cb <command>`) does the mechanical work; the slash commands call it and fall
back to the playbooks when code cannot run. Python 3.9+, standard library only. Every command has `--help`. Optional:
`pip install pyyaml pytest`, `python-jobspy` (Indeed, LinkedIn, Glassdoor, Google), `weasyprint` or Chrome/Edge (PDFs),
Chrome (tab filling), `pdftotext` or `pypdf` (PDF read-back), free keys for Adzuna, Jooble and USAJOBS.

| Command | Does |
|---|---|
| `init`, `doctor`, `packs`, `sources` | Make `me/`; check what works here; list profession packs; list sources for your countries and places to check by hand |
| `search [--broaden]` | 20 employer job systems, 20 named boards and any careers, agency or union page; title families widened step by step (polite, cached, blocked sites never retried) |
| `employers build\|pull\|check` | Your own employer list: find each employer's job system, read its openings, flag dead boards |
| `score` | Profession-pack scoring, deal breakers, pay floors, caps, 2 per employer in 30 days; picked and passed-over lists with reasons |
| `tailor <#>`, `proof`, `ats` | Resume (3 one-column templates, one-page fit) and cover letter from your record only; claims table; PDF; ATS gate with PDF read-back. Proof-of-work page |
| `answers` | Screening questions from your answer bank and the pack; consents, bot checks and judgement calls go to you |
| `fill` | Apply sheet and route kit (online, email, phone, walk-in, paper, agency); or filled browser tabs (L4). Never presses Submit or ticks consent boxes; stops at bot checks |
| `track`, `status`, `dashboard`, `digest` | Tracker (CSV, SQLite, Excel; sync to Sheets, Notion, Airtable), proof-based verification, status, `me/dashboard.html` |
| `inbox`, `replies` | Job email read-only (IMAP, Gmail API or .eml): confirmations become proof, replies sorted with next steps, login codes, reply drafts |
| `notify`, `schedule`, `daily` | Alerts to your own phone or email; daily timers (launchd, systemd, cron, Task Scheduler) with a kill switch |
| `outreach` | Drafts by default; sends only what you approved, capped, spaced, weekday hours |
| `interview`, `offer`, `network`, `pace`, `measure` | Interview pack, offer comparison and counter draft, referral asks, weekly pace, reply rates |

Full list: `COMMANDS.md`. Tests: `python3 -m pytest -q tests/unit` and `python3 tests/check.py`.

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
| callback/ | The engine (`python3 -m callback`) |
| scripts/ | `cb`, `init_me.py`, `ats_check.py`, `build_adapters.py` |
| tests/ | Repo checks and unit tests |

Your own data goes in `me/` (gitignored) or wherever you choose. The repo itself never holds personal details.

## License

Code is MIT. Playbooks, templates and packs are CC BY 4.0. See LICENSE.
