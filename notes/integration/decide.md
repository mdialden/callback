# Integration: decide (score, select, dedupe, answers, claims, profile, packs)

Owner files changed: callback/score.py, select.py, dedupe.py, answers.py, claims.py, profile.py, packs/professions/*.
Tests: tests/unit/test_decide.py (91 tests, offline). All old call signatures still work.

## CLI (callback/cli.py)

1. `cmd_score`:
   - Replace `effective_policy(prof.policy, prof.search, prof.answers, prof.skills())` with `pol = prof.scoring_policy()`.
     This adds the profession pack (families, excluded titles, level signals, keyword weights, licences), the
     person's credentials and the facts.yaml employer conflicts.
   - Replace `select(kept, pol, tr.rows())` with
     `picked, rejected = select_jobs(kept, pol, tr.rows(), prior_picks=_prior_picks(), limit=a.limit)`
     where `_prior_picks()` reads `me/runs/*/selected.json` (each row has `selected_at` and `tier`).
     Write `rejected.json` next to `selected.json`; show rejected reasons under `--show-dropped`.
   - New flag: `--limit N` (cap for this run).
2. `cmd_answers`: pass the pack and more context:
   `answer(q, prof.answers, {"country", "lane", "region", "company", "pay", "referrer", "source_label"}, kind, options, pack=prof.pack())`.
   New flags: `--lane`, `--company`, `--pay "<posted pay text>"`, `--referrer`.
3. `cmd_tailor` and `cmd_interview`: use `prof.pack()` instead of `tools.load_pack(field)`; it supports a list of
   pack ids and `includes:` (retail-hospitality = retail + hospitality). `tools.load_pack` can then call
   `profile.load_pack`.
4. New subcommand (optional): `python3 -m callback packs` -> `profile.list_packs()`; `packs show <id>`.

## Fill (callback/fill/forms.py, owned by apply)

- `plan_fill`: call `bank.answer(..., pack=ctx.get("pack"), essay_hook=ctx.get("essay_hook"))` and handle two new
  statuses: `skip` (leave blank on purpose, not a Needs-you item) and `draft` (essay drafted by the hook: show it,
  run `claims.check` on it, never fill it without the person reading it). Treat `draft` like `leave` with the draft
  in the apply sheet.
- New key `human_check` (bot questions) should make the outcome `Blocked` or `Needs you`, never filled.
- `answers.answer_all(fields, answers, ctx, pack)` and `answers.needs_you(results)` are available for apply sheets.
- Context keys the bank now reads: `country`, `lane`, `region`, `company`, `pay` or `pay_range`, `referrer`,
  `source_label`, `start_date` (for date pickers), `local` (True when the role is in the person's own area;
  relocation questions then go to the person), `years_total`.

## Build (callback/build.py, owned by documents)

- `claims.check` has new optional args `research=` (cited notes; numbers and details in them are allowed) and
  `industry=`. Pass `research=` the pack's research.md text when it exists, instead of only `cited=`.
- New rules may appear in claims.md: `credential`, `forbidden`, `conflict`, `unsourced`. `claims.summarize()` gives
  ok/errors/warnings/by_rule.

## Tracker (callback/tracker.py, owned by track)

- Optional: add a `selected_at` column so selection can count today's and this week's picks from the tracker
  (select reads `selected_at` from tracker rows and from prior_picks). Until then pass prior picks from runs.

## Templates (shared files)

- templates/policy.yaml `scoring:` new optional keys:
  `hard_exclude_title` (regex), `pack_family_pts` (default 7), `years: {have, sweet_spot: [min, max], sweet_spot_pts,
  over_ask_penalty_per_year, drop_over_by}`, `level: {boost: {re, pts}, years_required: [{min, pts}]}`,
  `ats_bonus: {greenhouse: 1, ...}`, `missing_licence_pts` (default -2), `off_lane_pts`,
  `schedule_fit: {conflict_pts: -2, on_conflict: penalize|drop}`, `pay: {floors: {CAD: , USD: }, by_lane: {<lane>: },
  below_pts, target, at_or_above_target_pts}`. Lanes accept `not_re`. Top level: `conflict_employers: []`.
  `selection:` also reads `tier_a_per_day`.
- templates/answers.yaml: add `eligibility.own_vehicle`, `eligibility.vulnerable_sector_ok`, `field.pack` (one id or a
  list), `field.years_total`. `self_id.nearest_option_rule` values: `pick_nearest` (ask the person) or
  `prefer_not_to_say` (pick the decline option).
- templates/facts.yaml: add `warn_phrases: []`; `employer_conflicts` entries may be a name or
  `{employer, company_pattern, industry_pattern, current_employer, rule}`; `forbidden_claims` entries may be regexes.
- packs/professions/_schema.yaml is updated (new: `includes`, `re` on licences and families, `match` on screening
  questions, `physical_notes`). Onboarding (blocks/05 question 5j) can now save pack answers to
  `answers.yaml field.pack_questions.<key>`; the bank answers live form questions that match `match`.

## New packs

transport-driving, cleaning-facilities, security, childcare, customer-service, finance-accounting, first-job, newcomer,
manufacturing, retail, hospitality. `retail-hospitality` now includes retail + hospitality. Driving moved out of
warehouse-logistics into transport-driving. Docs that list packs (PLAN.md section 2, blocks/12-reference.md) may want
the new ids.
