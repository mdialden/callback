# Callback

A job search system you drop into any AI chat or agent. It runs the whole search with you, for any kind of work, and you press Submit.

## What it does

Callback asks you about your work and your goals, builds one verified record of your experience, then searches, scores, tailors and prepares each application. It tracks everything, watches for replies and reminds you to follow up. It works for trades, healthcare and care work, retail, hospitality, warehouse and logistics, education, public sector, nonprofit, creative, office and tech roles, first jobs, career changes, newcomers to a country, shift and seasonal work, and senior roles.

You do not need a resume, a laptop or any tech experience to start. You can describe your work out loud and it writes it up. It asks how much explanation you want and talks to you at that level the whole way.

## The loop

1. **Record:** one verified list of your work, skills, tickets and facts. Nothing is ever invented.
2. **Search wide, score hard:** online boards, government job banks, employers' own sites, agencies, unions, hiring events.
3. **Prepare:** a resume and cover letter that pass an ATS check, answers to the form's questions, and the route that fits: a filled online form, a phone script, a walk-in kit, or an email.
4. **You submit.**
5. **Track and follow up:** proof of every application, replies sorted, follow-ups on time, interview prep, offer comparison.

## Start in 60 seconds

- **Claude Code, Codex, Cursor or another agent:** open this folder and say "start". It installs its slash commands and shows what it can do.
- **ChatGPT, Gemini, Claude.ai, or any chat app (phone too):** sign in (a free account is enough), then paste the whole of `ONBOARDING.md` into a new chat. Keep the state pack it prints after each block; paste it into a new chat to continue. For a lasting setup, use the folder for your tool in `adapters/`.

It begins by asking how comfortable you are with tech, then shows a capability card: what it can do in your tool, every command, and which ones need your permission. Then it starts the setup interview, about 25 minutes.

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
| ONBOARDING.md | The paste-in prompt (generated: CORE.md + blocks/) |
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

Your own data goes in `data/` (gitignored) or wherever you choose. The repo itself never holds personal details.

## License

Code is MIT. Playbooks, templates and packs are CC BY 4.0. See LICENSE.
