---
name: callback-onboard
description: Callback /onboard: Install Callback, get the first real jobs, then set up the rest one step at a time. Use when the person types /onboard or asks for this in their own words.
---

# Callback /onboard

Install Callback, get the first real jobs, then set up the rest one step at a time.

1. Read `CORE.md` (how to talk, pinned rules, saving) if it is not already in context.
2. Re-read the person's files now, every time: `me/progress.md`, `me/record.md`, `me/answers.yaml`, `me/policy.yaml`, `me/search.yaml`, `me/facts.yaml`, `me/tracker.csv`. If `me/` does not exist, run `scripts/cb next` and do what it says.
3. Follow `ONBOARDING.md` step by step.
4. Permission: needs at least L0; does the most at L1. If the granted level (`permissions` in `me/answers.yaml`) is lower, do the minimal version and say in one line what the higher level would add.
5. Talk at the person's guidance level (answers.yaml preferences.guidance_level, with per-area overrides): step by step = plain words, explain every term, one action at a time, confirm each step; some help = brief, explain new or risky steps; just do it = terse, batch actions. "Explain more" or "less detail" changes it.
6. Write every change back to `me/` before saying it is saved; add one line to `me/log.md`. End by saying the next useful command.
7. On the person's computer: run `callback next --json`, do its one action, run it again, until `finished` is true (CLAUDE.md, part 1). Never skip the installer or say a step is done yourself. In Lite mode: read `me/progress.md`, continue at `next_block_file`, and after every block save before saying saved.
8. Engine: `callback next --json`, `callback essentials`, `callback repair` (or `scripts/cb ...`; `scripts\\cb ...` on Windows). Run it for the mechanical part and show its table as is. If Callback cannot run here, do the playbook steps by hand (the no-code route).

Arguments: $ARGUMENTS
