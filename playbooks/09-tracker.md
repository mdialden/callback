# 09 Tracker and status (/track, /status)

## Goal
One place that shows every application, its proof and its next step, in the tool the person chose. And one full status table on request.

## Inputs
- Tracker choice from onboarding. Schema in `templates/tracker.csv`.

## Steps
**Engine.** `callback track` lists rows; `track update <id> --set status=submitted`, `track verify <id> --proof "..."`, `track sync` (Sheets, Notion, Airtable), `track export` and `track import` (chat artifact). `callback status` and `dashboard` show where everything stands. If Callback cannot run here, do the steps below by hand; the result is the same files.

1. **Set up** the tracker in their tool with the schema columns. Status has a dropdown where the tool supports it.
   - **Sheets or Excel:** tab `applications`, tab `events`; status dropdown; freeze the header.
   - **Notion or Airtable:** a database with select fields and an `events` relation.
   - **CSV or local database:** two files or tables; `dedupe_key` unique.
   - **Chat artifact:** a table built from JSON; give them a copy of the JSON to save.
   - **Table in chat (phone):** a short table; reprint on /status.
2. **Write rows** safely: look up by `dedupe_key` (employer + title, normalized) before adding; update instead of duplicating.
3. **Statuses:** found, shortlisted, packed, filled, ready, needs_you, submitted, confirmed, replied, interview, offer, accepted; or rejected, withdrawn, skipped, blocked, closed, outside_area. The engine sets `outside_area` by itself on untouched picks when the search moves to another place, and opens them again when it moves back; anything the person worked on stays. `callback track --status outside_area` shows them with the reason. Applied and sent mean submitted. Confirmed needs proof (a confirmation email or page).
4. **Events:** log every change as an event (time, kind, detail).
5. **Follow-up date:** set 7 days after submitting (or their chosen gap).
6. **/status** prints every open item in one table, nothing dropped, each with its exact next step: Needs you, Due (follow-ups, interviews, offers, closing dates, sent with no proof), Ready to send, Approve (outreach drafts), Setup (first-run steps left), Running. Use `templates/status-table.md`; the engine prints the same table (`callback status`).

## Outputs
- The tracker, up to date. A status table on request.

## Minimal vs Full
- **Minimal (L0):** a table in chat or an artifact; they save the copy.
- **L1:** a file in their folder.
- **Full:** Sheets, Notion, Airtable or a database, updated automatically by other commands.

## Rules that apply
- Proof (RULES.md): `confirmed` only with a confirmation page or email.
- Only secret names go in the tracker, never values.
- Talk at the person's guidance level (ONBOARDING.md).
