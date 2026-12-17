# 20 Update the kit (/update)

## Goal
Get new playbooks, packs and scripts without touching the person's data.

## Inputs
- L1 files. The kit's source (a git remote or a downloaded copy).

## Steps
**Engine.** No engine step. After an update, run `python3 tests/check.py` and `python3 -m callback doctor`. If Python cannot run here, do the steps below by hand; the result is the same files.

1. Show what changed (CHANGELOG or git log since their version).
2. Back up their data folder names first (record, answers, policy, search, facts, tracker, secret names) and confirm nothing under `me/` is touched.
3. Update only kit files: ONBOARDING.md, RULES.md, COMMANDS.md, playbooks, templates, packs, adapters, scripts.
4. Re-run the self-install for their tool so new commands appear.
5. Run `tests/check.py`. On failure, roll back.
6. List any new questions the update added to the bank, and ask them.

## Outputs
- Updated kit, changelog shown, rollback point.

## Minimal vs Full
- **Minimal:** tells them what is new; they download it.
- **Full (L1):** pulls and applies the update with a rollback.

## Rules that apply
- Never overwrite personal data.
- Talk at the person's guidance level (ONBOARDING.md).
