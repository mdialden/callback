# 03 Score and select (/score)

## Goal
Score every candidate 0 to 10 with plain reasons, and pick the ones worth their time this week.

## Inputs
- Candidate list from /search or pasted postings.
- `policy.yaml`, `answers.yaml` (pay floor, places, schedule, eligibility), `record.md`.
- The tracker, for dedupe and the per-employer cap.

## Steps
**Engine.** `python3 -m callback score` scores the latest `raw.json` with `me/policy.yaml` plus the profession pack and `me/facts.yaml` conflicts, picks with the caps and the 2-per-employer rule, and writes `selected.json`, `rejected.json` (with reasons) and `dropped.json`. `--limit N` caps this run; `--show-dropped` prints why roles were left out. If Python cannot run here, do the steps below by hand; the result is the same files.

**How it picks.** No job board fills more than about 40% of the picks while another source has a role nearly as good. Someone who wants local work gets local roles first when scores are equal, and remote roles stay under the same share. A remote role that does not say which countries it is open to is never picked. It is listed under "Passed over" with "remote, country not clear". Show those to the person and offer to check them.

1. **Hard filters first** (drop, with the reason): blocked employers or title patterns, outside their places and modes, eligibility they do not meet (licence, citizenship-only, wrong country for a remote role), pay clearly under their floor, closed or past the closing date, already applied (employer + title), 2 applications to this employer in the last 30 days.
2. **Score what is left** on these parts, weighted by `policy.yaml`:
   - Title family match.
   - Level fit (over-level and under-level both lose points).
   - Years asked vs years they have.
   - Must-have skills and tickets the record covers.
   - Place and commute lane.
   - Schedule fit (shifts, nights, weekends against their availability).
   - Pay vs their floor and target.
   - Freshness (posted under 72 hours scores higher; older than 30 days scores lower).
3. Convert to 0 to 10 and give two or three short reasons for each.
4. **Tier:** A (8+), B (6 to 7.9), C (below 6). Keep the weekly A quota from `policy.yaml`.
5. Show the top list as a table and ask which to do now.

## Outputs
- Scored list with tier, score, reasons, family.
- Tracker rows set to `found` or `shortlisted`.

## Minimal vs Full
- **Minimal (L0):** AI scores pasted postings in chat.
- **Full (scripts, later phase):** deterministic scoring from `policy.yaml`, with the AI only explaining.

## Rules that apply
- Proof and caps (RULES.md): max 2 per employer in 30 days, dedupe.
- Never raise a score by assuming a fact the record lacks; mark it "Needs you".
- Talk at the person's guidance level (ONBOARDING.md).
