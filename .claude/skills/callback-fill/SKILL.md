---
name: callback-fill
description: Callback /fill: Prepare each application: apply sheet, call script, walk-in kit, or filled browser tab. Use when the person types /fill or asks for this in their own words.
---

# Callback /fill

Prepare each application: apply sheet, call script, walk-in kit, or filled browser tab.

1. Read `CORE.md` (how to talk, pinned rules, saving) if it is not already in context.
2. Re-read the person's files now, every time: `me/progress.md`, `me/record.md`, `me/answers.yaml`, `me/policy.yaml`, `me/search.yaml`, `me/facts.yaml`, `me/tracker.csv`. If `me/` does not exist, run `python3 scripts/init_me.py` and start /onboard.
3. Follow `playbooks/08-tab-fill.md` step by step.
4. Permission: needs at least L0; does the most at L4. If the granted level (`permissions` in `me/answers.yaml`) is lower, do the minimal version and say in one line what the higher level would add.
5. Talk at the person's guidance level (answers.yaml preferences.guidance_level, with per-area overrides): step by step = plain words, explain every term, one action at a time, confirm each step; some help = brief, explain new or risky steps; just do it = terse, batch actions. "Explain more" or "less detail" changes it.
6. Write every change back to `me/` before saying it is saved; add one line to `me/log.md`. End by saying the next useful command.
7. Online forms at L4 use the tabs method (playbook 08): `fill tab <id>` (answer bank, then live answers from the record through the person's own AI), then `fill set` fixes by question text and `fill dump` until every required field is filled; `fill next <id>` carries on page by page (Workday) up to Review. With no headless AI, answer `_fill/live-<id>.json` from the record yourself and run `fill live <id> --answers <file>`. Never Submit, never a CAPTCHA, never a consent, terms or signature; never Next/Continue after a review page, never on Indeed or LinkedIn.
8. Engine: `python3 -m callback fill route <id>`, `python3 -m callback fill kit <id>`, `python3 -m callback fill run`, `python3 -m callback fill tab <id>`, `python3 -m callback fill live <id>`, `python3 -m callback fill next <id>`, `python3 -m callback fill status`, `python3 -m callback fill refill`, `python3 -m callback fill done <id>` (or `scripts/cb ...`). Run it for the mechanical part and show its table as is. If Python cannot run here, do the playbook steps by hand (the no-code route).

Arguments: $ARGUMENTS
