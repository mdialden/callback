---
name: callback-fill
description: Callback /fill: Apply to picked roles in one go ("apply to these", "the top five", "finish the stuck ones", "I submitted those"): forms filled, files attached, Submit left to the person; or an apply sheet, call script or walk-in kit. Use when the person types /fill or asks for this in their own words.
---

# Callback /fill

Apply to picked roles in one go ("apply to these", "the top five", "finish the stuck ones", "I submitted those"): forms filled, files attached, Submit left to the person; or an apply sheet, call script or walk-in kit.

1. Read `CORE.md` (how to talk, pinned rules, saving) if it is not already in context.
2. Re-read the person's files now, every time: `me/progress.md`, `me/record.md`, `me/answers.yaml`, `me/policy.yaml`, `me/search.yaml`, `me/facts.yaml`, `me/tracker.csv`. If `me/` does not exist, run `scripts/cb next` and do what it says.
3. Follow `playbooks/08-tab-fill.md` step by step.
4. Permission: needs at least L0; does the most at L4. If the granted level (`permissions` in `me/answers.yaml`) is lower, do the minimal version and say in one line what the higher level would add.
5. Talk at the person's guidance level (answers.yaml preferences.guidance_level, with per-area overrides): step by step = plain words, explain every term, one action at a time, confirm each step; some help = brief, explain new or risky steps; just do it = terse, batch actions. "Explain more" or "less detail" changes it.
6. Write every change back to `me/` before saying it is saved; add one line to `me/log.md`. End by saying the next useful command.
7. Online forms (L4): run `callback apply <ids> --json` (or `--top N`), then do the one thing in `next`, and repeat until it says done. "Carry on" is `callback apply`; "I submitted those" is `callback apply --submitted`. Questions marked for the record are yours to look up, with the exact words that prove each answer; the rest you ask the person in one message. The other `fill` commands are for one tab that needs a hand (`notes/FORM-SYSTEMS.md`). Never Submit, never a CAPTCHA, never a consent, terms or signature.
8. Engine: `callback apply <ids> --json`, `callback apply --top <n> --json`, `callback apply --answers <json>`, `callback apply --submitted`, `callback fill route <id>`, `callback fill kit <id>`, `callback fill run`, `callback fill tab <id>`, `callback fill live <id>`, `callback fill next <id>`, `callback fill status`, `callback fill refill`, `callback fill done <id>` (or `scripts/cb ...`; `scripts\\cb ...` on Windows). Run it for the mechanical part and show its table as is. If Callback cannot run here, do the playbook steps by hand (the no-code route).

Arguments: $ARGUMENTS
