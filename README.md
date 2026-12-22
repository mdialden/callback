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

## Quick start: put it on your computer

You need a Mac, Windows or Linux computer. You do not need git, Python, an administrator password or any tech experience.

**With Claude Code or another AI tool that can use files on your computer** (Codex, Gemini CLI, Antigravity, Cursor): download this repo (the green **Code** button, then **Download ZIP**), unpack it in your home folder, open that folder in the tool and type **start**. The AI asks for one yes, installs everything, asks three questions and shows you real jobs. After that you just talk: "look every morning", "connect my email", "good morning", "apply to the top five". You press Submit.

**Without one,** start in a terminal, as below, and open the folder in an AI tool later.

**Mac or Linux.** Open the Terminal app, paste this line and press Enter:

```
curl -fsSL https://raw.githubusercontent.com/mdialden/callback/main/install.sh | sh
```

**Windows.** Open PowerShell from the Start menu, paste this line and press Enter:

```
irm https://raw.githubusercontent.com/mdialden/callback/main/install.ps1 | iex
```

This is what happens:

1. **It installs a real job scraper** in a folder called `callback` in your home folder, with its own private Python. It takes one to three minutes. Everything stays in that folder, except the `callback` command and one line in your terminal settings that helps your computer find it. `callback uninstall` takes all of it out again.
2. **It asks three questions:** what work, where, and on-site, hybrid or remote.
3. **It searches for real jobs** and shows you the best ones with links. This takes a few minutes.
4. **It offers to search every morning by itself.** If you say yes, your computer does one run straight away to prove that it works.

Then open the `callback` folder in an AI tool that can use files on your computer (Claude Code, Codex, Gemini CLI, Antigravity, Cursor) and type **start**. It asks about your work history, writes your resumes and prepares applications. You press Submit.

Stuck? `callback next` always says the one thing to do now. `callback repair` tests every part and fixes what it can. If the terminal does not know `callback`, open a new window.

Your answers stay in the `me/` folder on your computer. It is never uploaded or committed.

## Lite mode: only a chat, or a phone

Claude.ai, ChatGPT, the Gemini app or any other chat cannot run the scraper. They can still build your record, write resumes and look things up while you chat. Nothing searches by itself.

- **Claude.ai, ChatGPT or Gemini app:** make a Project or a Gem, add this repo (GitHub connector or uploaded files), paste the matching instructions (`adapters/claude-ai/PROJECT-INSTRUCTIONS.md`, `adapters/chatgpt/INSTRUCTIONS.md` or `adapters/gemini/GEM-INSTRUCTIONS.md`), and say "start". If you make your own copy of the repo, make it **Private**.
- **Any other chat:** paste all of `ONBOARDING.md` into a new chat and say "start". After each block, copy the state pack it prints into a note, so you can continue later.

`callback card` shows what it can do where you are, every command, and which ones wait for your permission.

## The loop

1. **Record:** one verified list of your work, skills, tickets and facts.
2. **Search wide, score hard:** online boards, government job banks, employers' own sites, agencies, unions, hiring events.
3. **Prepare:** a resume and cover letter that pass an ATS check, answers to the form's questions, and the route that fits.
4. **You submit.**
5. **Track and follow up:** proof of every application, replies sorted, follow-ups on time, interview prep, offer comparison.

Where it can write files, it saves after every step to `me/` (`record.md`, `answers.yaml`, `policy.yaml`, `search.yaml`, `facts.yaml`, the tracker, progress, and a pack per role). The engine reads exactly these files at the start of every command, so nothing drifts and nothing is lost. To see a full folder, try `callback --me examples/demo-persona-lab status`.

## The engine

`callback <command>` does the mechanical work; the slash commands call it. The installer gives it a private Python with `python-jobspy` (Indeed, LinkedIn, Google, ZipRecruiter), Playwright, PyYAML and pypdf, in exact versions that are checked against checksums. It uses your Chrome or Edge, and adds a private Chromium only when you have neither. Every command has `--help`. Free keys for Adzuna, Jooble and USAJOBS widen the search.

| Command | Does |
|---|---|
| `next`, `essentials` | The one thing to do now, checked for real; the three questions a search needs |
| `repair`, `uninstall` | Test every part and fix what can be fixed; take Callback off this computer and keep your files |
| `card`, `doctor` | The capability card and your permission levels; what works on this computer |
| `packs`, `sources` | List profession packs; list sources for your countries and the places to check by hand |
| `search [--broaden]` | 20 employer job systems, 20 named boards and any careers, agency or union page; title families widened step by step (polite, cached, blocked sites never retried) |
| `employers build\|pull\|check` | Your own employer list: find each employer's job system, read its openings, flag dead boards |
| `score` | Profession-pack scoring, deal breakers, pay floors, caps, 2 per employer in 30 days; picked and passed-over lists with reasons |
| `tailor <#>`, `proof`, `ats` | Resume (3 one-column templates, one-page fit) and cover letter from your record only; claims table; PDF; ATS gate with PDF read-back. Proof-of-work page |
| `answers` | Screening questions from your answer bank and the pack; consents, bot checks and judgement calls go to you |
| `apply` | From picked roles to filled forms in one go: documents, answers, files, every field read back. Stops before Submit, carries on after a crash, and looks for the proof after you sent it |
| `fill` | Apply sheet and route kit (online, email, phone, walk-in, paper, agency); or filled browser tabs (L4). Never presses Submit or ticks consent boxes; stops at bot checks |
| `status`, `track`, `dashboard`, `digest` | Every open item with its exact next step; the tracker (CSV, SQLite, Excel; sync to Sheets, Notion, Airtable) with proof-based verification; `me/dashboard.html` |
| `connect` | Job email and alerts, set up with your AI. Passwords are typed where the AI cannot see them and kept in your computer's password store; `connect --remove` takes them out |
| `inbox`, `replies` | Job email read-only (IMAP, Gmail, Outlook or .eml): confirmations become proof, replies sorted with next steps, login codes, reply drafts |
| `briefing` | What is new, who replied, follow-ups with drafts, dates, what is broken and the first thing to do; written every morning by the timer |
| `mcp` | The same steps as tools for AI apps that speak MCP; `connect ai` adds it to them. No tool submits, sends or shows a secret |
| `notify`, `schedule`, `daily` | Alerts on this computer, your phone or email; a timer (launchd, systemd, cron, Task Scheduler) that runs the whole morning and an evening look for replies, catches up after sleep, keeps a list of its runs and has a stop switch |
| `outreach` | Drafts by default; sends only what you approved, capped, spaced, weekday hours |
| `interview`, `offer`, `network`, `pace`, `measure` | Interview pack, offer comparison and counter draft, referral asks, weekly pace, reply rates |

Full list: `COMMANDS.md`. For contributors: `uv run --with pytest --with pyyaml python tests/check.py` runs every check and the unit tests.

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
| me/ | Your own files, made by the installer; gitignored |
| install.sh, install.ps1 | The installers for Mac and Linux, and Windows |
| .engine/ | The private Python, scraper and logs, made by the installer; gitignored |
| .claude/ | Claude Code commands, skills and one start hook (generated) |
| CORE.md | The slim core: how to talk, pinned rules, state pack, router |
| blocks/ | One script per onboarding block, asked word for word |
| RULES.md | The rails |
| COMMANDS.md | Every command and the playbook behind it |
| playbooks/ | One file per command |
| templates/ | Record, answer bank, policy, search, facts, resume, cover letter, tracker |
| packs/ | Profession and country packs (data, easy to add to) |
| adapters/ | Setup for Claude Code, ChatGPT, Gemini, Claude.ai, plain chat and other agents |
| examples/ | Three synthetic people, each a complete `me/` folder (try one: `callback --me examples/demo-persona-lab status`) |
| callback/ | The engine |
| scripts/ | `cb` (the same as `callback`, from this folder), the pinned package list, builders |
| tests/ | Repo checks and unit tests |
| notes/ | Known gaps |

Your own data goes in `me/` (gitignored) or wherever you choose. The repo itself never holds personal details.

## License

Code is MIT. Playbooks, templates and packs are CC BY 4.0. See LICENSE.
