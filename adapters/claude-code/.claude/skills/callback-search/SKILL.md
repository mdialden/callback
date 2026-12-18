---
name: callback-search
description: Callback /search: Find openings across every channel that fits the person's field. Use when the person types /search or asks for this in their own words.
---

# Callback /search

Find openings across every channel that fits the person's field.

1. Read `CORE.md` (how to talk, pinned rules, saving) if it is not already in context.
2. Re-read the person's files now, every time: `me/progress.md`, `me/record.md`, `me/answers.yaml`, `me/policy.yaml`, `me/search.yaml`, `me/facts.yaml`, `me/tracker.csv`. If `me/` does not exist, run `python3 scripts/init_me.py` and start /onboard.
3. Follow `playbooks/02-search.md` step by step.
4. Permission: needs at least L0; does the most at L2. If the granted level (`permissions` in `me/answers.yaml`) is lower, do the minimal version and say in one line what the higher level would add.
5. Talk at the person's guidance level (answers.yaml preferences.guidance_level, with per-area overrides): step by step = plain words, explain every term, one action at a time, confirm each step; some help = brief, explain new or risky steps; just do it = terse, batch actions. "Explain more" or "less detail" changes it.
6. Write every change back to `me/` before saying it is saved; add one line to `me/log.md`. End by saying the next useful command.
7. Engine: `python3 -m callback search`, `python3 -m callback search --broaden`, `python3 -m callback sources`, `python3 -m callback employers build`, `python3 -m callback employers pull`, `python3 -m callback employers signals` (or `scripts/cb ...`). Run it for the mechanical part and show its table as is. If Python cannot run here, do the playbook steps by hand (the no-code route).

Arguments: $ARGUMENTS
