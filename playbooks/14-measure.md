# 14 Measure (/measure)

## Goal
Find what is working and steer: more of what gets replies, less of what does not.

## Inputs
- Tracker rows with submitted dates, family, source, route, resume variant, replies.

## Steps
**Engine.** `python3 -m callback measure` gives reply and interview rates by role family, resume variant, route (online, email, phone, walk-in, agency, paper), source, lane, tier, job system and days since sent, on matured applications only, then a grow / cut / hold / too-early list. Replies come from the tracker row or its event log (`inbox` writes both). `--json` gives the same numbers for another tool; `--save` also writes `me/measure.md`. `status` shows a one-line summary and `dashboard` the tables by resume variant, route, source and lane. Settings: policy.yaml `measure.mature_business_days` (10) and `measure.min_n_to_steer` (20). If Python cannot run here, do the steps below by hand; the result is the same files.

1. **Count only mature applications:** submitted at least 10 business days ago.
2. **Reply rate** by role family, place lane, source, route (online, email, walk-in, agency) and resume variant.
3. **Only steer on enough data:** a grow or cut call needs at least 20 mature applications in that group. Below that, say "too early, n = X".
4. Recommend: grow the best groups, cut the weakest, test one change at a time (a new family, a new resume variant, a different route).
5. Weekly review at their chosen time.

## Outputs
- A short table and up to three changes for next week.

## Minimal vs Full
- **Minimal:** weekly review in chat from the tracker.
- **Full:** automatic report from the tracker each week.

## Rules that apply
- Count `confirmed` and `submitted` separately; say how many are unverified.
- Small samples are hints: every group under the minimum is shown as "too early" with its n, never as a grow or cut call.
- Talk at the person's guidance level (ONBOARDING.md).
