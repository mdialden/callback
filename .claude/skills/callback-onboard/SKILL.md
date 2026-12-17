---
name: callback-onboard
description: Callback /onboard: Start or resume the setup interview. Use when the person types /onboard or asks for this in their own words.
---

# Callback /onboard

Start or resume the setup interview.

1. Read `CORE.md` (how to talk, pinned rules, saving) if it is not already in context.
2. Re-read the person's files now, every time: `me/progress.md`, `me/record.md`, `me/answers.yaml`, `me/policy.yaml`, `me/search.yaml`, `me/facts.yaml`, `me/tracker.csv`. If `me/` does not exist, run `python3 scripts/init_me.py` and start /onboard.
3. Follow `ONBOARDING.md` step by step.
4. Permission: needs at least L0; does the most at L0. If the granted level (`permissions` in `me/answers.yaml`) is lower, do the minimal version and say in one line what the higher level would add.
5. Talk at the person's guidance level (answers.yaml preferences.guidance_level, with per-area overrides): step by step = plain words, explain every term, one action at a time, confirm each step; some help = brief, explain new or risky steps; just do it = terse, batch actions. "Explain more" or "less detail" changes it.
6. Write every change back to `me/` before saying it is saved; add one line to `me/log.md`. End by saying the next useful command.
7. Read `me/progress.md`; continue at `next_block_file`. After every block write the answers to `me/` and update `me/progress.md` before saying saved.
8. Engine: `python3 -m callback init`, `python3 -m callback packs` (or `scripts/cb ...`). Run it for the mechanical part and show its table as is. If Python cannot run here, do the playbook steps by hand (the no-code route).

Arguments: $ARGUMENTS
