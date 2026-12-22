---
name: callback-outreach
description: Callback /outreach: Messages to hiring managers and recruiters from an approved queue. Use when the person types /outreach or asks for this in their own words.
---

# Callback /outreach

Messages to hiring managers and recruiters from an approved queue.

1. Read `CORE.md` (how to talk, pinned rules, saving) if it is not already in context.
2. Re-read the person's files now, every time: `me/progress.md`, `me/record.md`, `me/answers.yaml`, `me/policy.yaml`, `me/search.yaml`, `me/facts.yaml`, `me/tracker.csv`. If `me/` does not exist, run `scripts/cb next` and do what it says.
3. Follow `playbooks/12-outreach.md` step by step.
4. Permission: needs at least L0; does the most at L5. If the granted level (`permissions` in `me/answers.yaml`) is lower, do the minimal version and say in one line what the higher level would add.
5. Talk at the person's guidance level (answers.yaml preferences.guidance_level, with per-area overrides): step by step = plain words, explain every term, one action at a time, confirm each step; some help = brief, explain new or risky steps; just do it = terse, batch actions. "Explain more" or "less detail" changes it.
6. Write every change back to `me/` before saying it is saved; add one line to `me/log.md`. End by saying the next useful command.
7. Engine: `callback outreach list`, `callback outreach draft --to <address>`, `callback outreach approve <id>`, `callback outreach open <id>`, `callback outreach sent <id>` (or `scripts/cb ...`; `scripts\\cb ...` on Windows). Run it for the mechanical part and show its table as is. If Callback cannot run here, do the playbook steps by hand (the no-code route).

Arguments: $ARGUMENTS
