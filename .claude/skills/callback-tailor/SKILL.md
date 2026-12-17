---
name: callback-tailor
description: Callback /tailor: Make a resume and cover letter for one role, checked against the record. Use when the person types /tailor or asks for this in their own words.
---

# Callback /tailor

Make a resume and cover letter for one role, checked against the record.

1. Read `CORE.md` (how to talk, pinned rules, saving) if it is not already in context.
2. Re-read the person's files now, every time: `me/progress.md`, `me/record.md`, `me/answers.yaml`, `me/policy.yaml`, `me/search.yaml`, `me/facts.yaml`, `me/tracker.csv`. If `me/` does not exist, run `python3 scripts/init_me.py` and start /onboard.
3. Follow `playbooks/04-tailor.md` step by step.
4. Permission: needs at least L0; does the most at L1. If the granted level (`permissions` in `me/answers.yaml`) is lower, do the minimal version and say in one line what the higher level would add.
5. Talk at the person's guidance level (answers.yaml preferences.guidance_level, with per-area overrides): step by step = plain words, explain every term, one action at a time, confirm each step; some help = brief, explain new or risky steps; just do it = terse, batch actions. "Explain more" or "less detail" changes it.
6. Write every change back to `me/` before saying it is saved; add one line to `me/log.md`. End by saying the next useful command.
7. Run `python3 -m callback tailor <id>` (it writes `me/packs/<id>/` resume.html and .pdf, cover.md, claims.md, ats.txt, and fails if a line is not backed by the record or the ATS check fails). If Python cannot run here, write `resume.html` from `templates/resume.html`, `cover.md` and `claims.md` (the claims table) by hand, then run `python3 scripts/ats_check.py me/packs/<id>/resume.html --keywords "<must-haves>"` and save it as `ats.txt`. Do not show the resume as ready until the check passes.
8. Engine: `python3 -m callback tailor <id>`, `python3 -m callback ats <file> --posting <posting.txt> --record me/record.md` (or `scripts/cb ...`). Run it for the mechanical part and show its table as is. If Python cannot run here, do the playbook steps by hand (the no-code route).

Arguments: $ARGUMENTS
