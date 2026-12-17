---
name: callback-fill
description: Callback /fill: Prepare each application: apply sheet, call script, walk-in kit, or filled browser tab. Use when the person types /fill or asks for this in their own words.
---

# Callback /fill

Prepare each application: apply sheet, call script, walk-in kit, or filled browser tab.

1. Read `RULES.md` and the "How to talk to the person" section of `ONBOARDING.md` if they are not already in context.
2. Load the person's state: `data/` (or the folder named in `data/LOCATION`): record.md, answers.yaml, policy.yaml, search.yaml, facts.yaml, tracker.
3. Follow `playbooks/08-tab-fill.md` step by step.
4. Permission: needs at least L0; does the most at L4. If the granted level is lower, do the minimal version and say in one line what the higher level would add.
5. Talk at the person's guidance level (answers.yaml preferences.guidance_level, with per-area overrides): step by step = plain words, explain every term, one action at a time, confirm each step; some help = brief, explain new or risky steps; just do it = terse, batch actions. "Explain more" or "less detail" changes it.
6. End by updating the tracker and saying the next useful command.

Arguments: $ARGUMENTS
