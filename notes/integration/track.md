# Integration: track (tracker.py, dashboard.py, tools.py)

All old entry points still work (CsvTracker, SqliteTracker, open_tracker, add, update, get, rows, events,
dashboard.write/render/latest_matches, tools.interview_sheet/sort_replies/offer_compare/network_list/pace/measure/
status_counts/load_pack). Tests: tests/unit/test_track.py (28, offline).

## Shared-file edits needed

1. templates/answers.yaml: add, under `tracker:` (names only, never secret values):
   ```yaml
   tracker_settings:
     sheet:                       # Google Sheet URL or key
     credentials_file:            # service-account JSON path (optional; else gspread OAuth)
     notion_database_id:
     notion_events_database_id:
     notion_token_env: NOTION_TOKEN
     airtable_base:
     airtable_table: applications
     airtable_events_table: events
     airtable_token_env: AIRTABLE_TOKEN
   ```
2. templates/tracker-events.csv header is `application_id,at,kind,detail`; the code now writes that order
   (before, it wrote `at,id,event,detail` rows under that header). Old files with `at,id,event,detail` are read and
   appended in their own order. No template change needed.
3. callback/http.py (not mine): `request()` caches every method, including POST and PATCH. Writes must never be
   cached. tracker.py passes `use_cache=False`, but the cache should be GET-only by default.
4. Status list grew to PLAN section 5: found, shortlisted, packed, filled, ready, needs_you, submitted, confirmed,
   replied, interview, offer, accepted, rejected, withdrawn, skipped, blocked, closed. Aliases accepted:
   applied/sent -> submitted, verified -> confirmed, expired -> closed, assessment/screen -> interview.
   playbooks/09-tracker.md step 3 could list ready, needs_you, accepted, closed too.
5. pytest is in ../.venv (python3 on PATH is 3.14 without pytest): `../.venv/bin/python -m pytest -q tests/unit`.

## CLI (callback/cli.py) changes

- `track update`: unknown fields and bad statuses now raise `tracker.TrackerError` (a ValueError); keep the
  existing `except (KeyError, ValueError)`.
- `track sync` (new action): `tracker.sync(open_tracker(kind), kind, prof.answers.get("tracker_settings") or {})`,
  print the returned line.
- `track export --json [PATH]`: `tracker.export_json(tr.rows(), tr.events(), Path(PATH or me/tracker.json))`.
- `track import FILE`: `rows, _ = tracker.import_json(Path(FILE)); tr.import_rows(rows)`; print inserted/updated
  counts. Verified rows without proof are imported as submitted, verified no.
- `track verify <id> --proof "email 2026-12-15: Application received" [--kind email|page|screenshot]`:
  `tr.mark_verified(id, proof, kind)`.
- Before marking submitted, warn when `len(tracker.company_recent(rows, company)) >= 2` (RULES: max 2 per employer
  in 30 days).
- When `open_tracker(...).note` is set, print it once (remote kinds mirror the local CSV).
- `dashboard`: pass the person's settings:
  `dashboard.write(rows, dashboard.latest_matches(), prof.name, **dashboard.settings_from(prof.answers, prof.policy))`
- `interview <id> [--format phone|video|in_person|working|panel|skills_test]`:
  `tools.interview_pack(prof, job, load_pack(field) if field else {}, fmt=a.format or "")` (replaces interview_sheet,
  which still works).
- `replies draft <id> --kind interview|assessment|offer|rejection|recruiter|follow_up|reschedule|withdraw|accept|decline`:
  `print(tools.reply_scaffold(kind, tr.get(id), prof.answers))`.
- `offer FILE [--counter NAME] [--ask N]`: read `hours_per_week` and `offers` as now; pass
  `floor=_num(answers.pay.floor)` to `offer_compare`; with --counter, print
  `tools.counter_scaffold(offer_named, prof.answers, other_offers, ask)`. Offer fields: base, unit (year|month|
  biweekly|week|day|hour), hours_per_week, bonus ("10%" or amount), signing_bonus, equity_total, vest_years,
  retirement_match, benefits_value, shift_premium_hourly, overtime_hours_week, pto_days, commute_minutes_day,
  commute_cost_day, onsite_days_week, notes.
- `network` subactions: `list` (as now), `add NAME --ask referral|intro|info_chat|reference|recruiter|agency|union
  [--company] [--role-id] [--relationship]`, `update ID --status to_ask|drafted|asked|agreed|referred|declined|no_reply|thanked`,
  `due`, `draft ID` -> `tools.NetworkTracker()` methods and `tools.referral_ask_scaffold(person, tr.get(role_id), answers)`.
  Data goes to me/network.csv (gitignored with me/).
- `measure`: unchanged call; it now uses business days, reports by family, source, lane, tier, resume variant and
  ATS, and gives grow/cut/hold only at matured n >= min_n.
- `pace`: unchanged call; it respects preferences.guidance_level (just_do_it prints one line).

## COMMANDS.md

Mention `track sync|export|import|verify`, `replies draft`, `offer --counter`, `network add|update|due|draft`,
`interview --format`.
