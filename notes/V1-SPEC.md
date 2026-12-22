# Callback v1: a job scraper that lives on the person's computer

Status: building. Branch `v1`. Supersedes PLAN.md principle 7 ("scripts are optional speed-ups"): on a computer the engine is the product; chat-only is Lite mode.

## Audit, 2026-12-21 (fresh clone, synthetic marketing persona, Denver, US)

| Measured | Result |
|---|---|
| Steps before the first real job appears | 5, after a 45-minute interview |
| What installs itself | Nothing. JobSpy is "optional", there is no private Python, no browser install, no installer |
| Openings kept, as shipped | 86 |
| Openings kept, with JobSpy installed | 88. Installing alone does not fix results |
| Kept rows from one remote board (Himalayas) | 73 of 88 |
| Kept rows in the person's own state | 13 of 88 |
| Indeed, live check: relevant local titles dropped by the literal title filter | includes "Sr. Marketing Operations Technologist", "Marketing Specialist", "Marketing Coordinator" |
| Top 6 picks that a US-only person cannot take | 3 of 6 (Argentina, Spain, Philippines), each scored about 10 and labelled "remote US" |
| Employer list shipped | Empty. In a mature private setup, direct employer boards are about four fifths of all postings found |
| Who decides setup is finished | The AI, by reading instructions. Nothing checks |

## Principles
1. Jobs first, interview later. Three questions (work, place, on-site or remote), then a real search.
2. Code decides what is done. The AI relays `callback next`; it cannot mark a step complete. Each step has a check that runs.
3. One yes covers the install; nothing needs an administrator password. Everything lives in one folder and `callback uninstall` removes it.
4. Failures explain themselves in plain words, with the one thing to do, and can be resumed.
5. RULES.md is unchanged: the person submits, consents are theirs, bot checks are never bypassed, facts only.

## Workstream A: install and guided setup (branch v1-install)
- `install.sh` (macOS, Linux) and `install.ps1` (Windows): get uv, a private Python, the packages (python-jobspy, pyyaml, playwright), Chromium when no Chrome or Edge exists, and a `callback` command. No git, Python or Node needed beforehand. Safe to run twice.
- `callback next`: a state machine with stages install, essentials, first search, daily timer, record, answers, first application, inbox. Prints one action, why, and how long. `--json` for the AI. A stage passes only when its check passes, and leaves a receipt in `me/receipts/`.
- `callback repair`: runs every check, fixes what it can, says plainly what it cannot.
- Harness files (CLAUDE.md, AGENTS.md, GEMINI.md, CORE.md, blocks): first action on a computer is to run the installer with the person's yes, then follow `callback next` until done. No walking through steps by description when a command can run. Guidance level (step by step, some help, just do it) changes the words, never the checks.
- Chat-only tools: say once that this is Lite mode, no scraper, and how to get the full one.
- Timer is offered right after the first successful search, and proved by one real scheduled run.
- CI on clean macOS, Windows and Ubuntu runners: install, `next`, a fixture search, timer install and removal, uninstall.

**Pass when:** on a clean machine a person with nothing installed reaches a list of real jobs in under 10 minutes with one command and three questions, on all three systems.

## Workstream B: a search that finds the right jobs (branch v1-search)
- Employer discovery that grows itself: every employer seen on any board goes through ATS detection, then its own board is read daily. Bounded per run, cached, stale boards retired and rechecked.
- A shipped starter list of public employer boards by country and field, built only from public sources, with a script that rebuilds and checks it.
- Title matching with word forms, abbreviations, seniority words and close equivalents, in three tiers (exact, close, stretch). Nothing silently dropped: a count and sample of what was left out.
- Remote eligibility: read the country list on remote roles. A role not open to the person's country is never picked.
- Source balance: no single board may crowd out the rest. Local roles are shown first for a person who wants local work.
- Source health: remember normal yield per source; flag one that goes quiet or blocked, and say so in `status`.
- A benchmark with labelled postings for at least five kinds of work (lab, warehouse, marketing, trades, retail or care), run in tests.

**Pass when:** on the benchmark, recall is at least 90% and precision of picks at least 80%; no pick is closed to the person's country; and a live run for each persona gives at least 3 times the relevant local openings of the 2026-12-21 baseline, or reports why that market is thin.

## The aim (corrected 2026-12-21)
A person drops this repo into their AI tool (Claude first) and talks. The AI sets up everything on their computer and then runs the job search with them: the scrapers, the morning run, the briefing, email, follow-ups, and applications filled in up to Submit. The AI is the interface. There is no separate app or page in v1.

## Workstream C: connections and automation
- The AI connects email with the person: the easiest safe route for their provider, secrets typed by the person where the AI cannot see them and kept in the computer's own password store. A live read proves it.
- Callback is an MCP server on this computer, so any AI tool that speaks MCP gets the same tools.
- The morning run does the whole job by itself: search, score, read job email, update the tracker, draft follow-ups and replies, prepare documents for the best roles, and write a briefing with the person's own AI. It sends a phone or desktop alert if they want one.
- "Good morning" in the AI tool opens that briefing and works through it with them.

**Pass when:** from a plain request in the AI tool, a person gets email connected, a morning run on the computer's own timer, and a briefing that is right about new roles, replies and follow-ups due.

## Workstream D: applications, end to end
- "Apply to these" takes roles from picked to filled in: documents, answers, browser, form, read back, and a short list of what the person must check. They press Submit.
- Many roles in one go, able to carry on after a crash, with proof of submission read from the page or email.

**Pass when:** in a test on copies of the main form systems, a batch of 10 roles reaches "Just Submit" or an honest "Needs you" with no wrong answer and nothing submitted.

## Workstream E: proof in a real AI tool
- Real Claude Code sessions in a fresh copy, with a made-up person who answers in plain words. Every place where the AI stalls, guesses, skips or claims something untrue becomes a fix and a repeatable test.
