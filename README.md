# Callback

Fork or link this repo to your AI, say "start", and it runs your whole job search with you. Any kind of work: trades, care, retail, warehouse, driving, public sector, office, tech, a first job or a new country. It works in Claude Code, Codex, Gemini CLI, Antigravity, Cursor, or a Claude.ai, ChatGPT or Gemini project. You press Submit.

## What it can do

- Builds one verified record of your work from a resume, a LinkedIn page, or you talking it through. Nothing is invented.
- Searches job boards, government job banks, employers' own job systems, agencies and unions for your titles and places.
- Scores each opening against what you said matters and picks the few worth your time.
- Writes a resume and cover letter per role from your record only, and checks both for applicant tracking systems.
- Prepares each application: answers to the screening questions, a filled form, a phone script, a walk-in kit or an email. You press Submit.
- Tracks every application with proof, reads replies, says when to follow up, preps interviews and compares offers.

It works for trades, healthcare and care work, retail, hospitality, warehouse and logistics, education, public sector, nonprofit, creative, office and tech, first jobs, career changes and newcomers. You do not need a resume or any tech experience. It asks how much explanation you want and keeps to that level.

## Quick start

First, get your own private copy: on GitHub press **Use this template**, then **Create a new repository**, set it to **Private**. Your answers live in a `me/` folder that is never committed.

**Claude Code, Codex, Gemini CLI, Antigravity, Cursor, Windsurf, Aider** (about 50 minutes to a first application)

1. `git clone <your copy> && cd callback`
2. Start your tool in that folder and say "start" (`claude "start"`, `codex "start"`, `gemini "start"`, or the agent chat in Cursor, Windsurf or Antigravity).
3. Answer the setup questions. It shows "Step N of 14" and the minutes left as you go, then runs your first search.

**Claude.ai, ChatGPT or the Gemini app** (no install)

1. Make a Project (Claude.ai, ChatGPT) or a Gem (Gemini) and add your copy of the repo, with the GitHub connector or as uploaded files.
2. Paste the matching instructions: `adapters/claude-ai/PROJECT-INSTRUCTIONS.md`, `adapters/chatgpt/INSTRUCTIONS.md` or `adapters/gemini/GEM-INSTRUCTIONS.md`.
3. Say "start". It keeps your files in the project, or in a Drive doc or Sheet you own.

**Any other chat, including a phone** (no account needed beyond the chat)

1. Open `ONBOARDING.md` and paste all of it into a new chat.
2. Say "start" and answer one block at a time.
3. After each block, copy the state pack it prints into a note. To continue later, paste `ONBOARDING.md` and the pack.

**From the terminal only**

1. `python3 -m callback init` makes `me/` and prints the 9 first-run steps.
2. `python3 -m callback setup` shows where you are (step N of 9, minutes left, the exact next command).
3. `python3 -m callback status` lists every open item with its next step; `python3 -m callback card` shows what works on this computer.

The first thing it shows in any tool is a capability card: what it can do there, every command, and which ones wait for your permission.

## The loop

1. **Record:** one verified list of your work, skills, tickets and facts.
2. **Search wide, score hard:** online boards, government job banks, employers' own sites, agencies, unions, hiring events.
3. **Prepare:** a resume and cover letter that pass an ATS check, answers to the form's questions, and the route that fits.
4. **You submit.**
5. **Track and follow up:** proof of every application, replies sorted, follow-ups on time, interview prep, offer comparison.

Where it can write files, it saves after every step to `me/` (`record.md`, `answers.yaml`, `policy.yaml`, `search.yaml`, `facts.yaml`, the tracker, progress, and a pack per role). The engine reads exactly these files at the start of every command, so nothing drifts and nothing is lost. To see a full folder, try `CALLBACK_ME=examples/demo-persona-lab python3 -m callback status`.

## The engine (when your AI can run code)

`python3 -m callback <command>` (or `scripts/cb <command>`) does the mechanical work; the slash commands call it and fall
back to the playbooks when code cannot run. Python 3.9+, standard library only. Every command has `--help`. Optional:
`pip install pyyaml pytest`, `python-jobspy` (Indeed, LinkedIn, Glassdoor, Google), `weasyprint` or Chrome/Edge (PDFs),
Chrome (tab filling), `pdftotext` or `pypdf` (PDF read-back), free keys for Adzuna, Jooble and USAJOBS.

| Command | Does |
|---|---|
| `init`, `setup`, `card`, `doctor` | Make `me/` and walk the 9 first-run steps; the capability card and your permission levels; what works on this computer |
| `packs`, `sources` | List profession packs; list sources for your countries and the places to check by hand |
| `search [--broaden]` | 20 employer job systems, 20 named boards and any careers, agency or union page; title families widened step by step (polite, cached, blocked sites never retried) |
| `employers build\|pull\|check` | Your own employer list: find each employer's job system, read its openings, flag dead boards |
| `score` | Profession-pack scoring, deal breakers, pay floors, caps, 2 per employer in 30 days; picked and passed-over lists with reasons |
| `tailor <#>`, `proof`, `ats` | Resume (3 one-column templates, one-page fit) and cover letter from your record only; claims table; PDF; ATS gate with PDF read-back. Proof-of-work page |
| `answers` | Screening questions from your answer bank and the pack; consents, bot checks and judgement calls go to you |
| `fill` | Apply sheet and route kit (online, email, phone, walk-in, paper, agency); or filled browser tabs (L4). Never presses Submit or ticks consent boxes; stops at bot checks |
| `status`, `track`, `dashboard`, `digest` | Every open item with its exact next step; the tracker (CSV, SQLite, Excel; sync to Sheets, Notion, Airtable) with proof-based verification; `me/dashboard.html` |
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
| examples/ | Three synthetic people, each a complete `me/` folder (point `CALLBACK_ME` at one to try the engine) |
| callback/ | The engine (`python3 -m callback`) |
| scripts/ | `cb`, `init_me.py`, `ats_check.py`, `build_adapters.py` |
| tests/ | Repo checks and unit tests |
| notes/ | Known gaps |

Your own data goes in `me/` (gitignored) or wherever you choose. The repo itself never holds personal details.

## License

Code is MIT. Playbooks, templates and packs are CC BY 4.0. See LICENSE.
