# Artifact tracker (Claude.ai)

When the person picks an artifact tracker:

- Build one artifact with a table view of the `applications` columns from `templates/tracker.csv`, a status filter, and a "Needs you" view. Keep `events` as a second tab.
- Store rows as JSON. Where the artifact can save data between visits, use that; otherwise, after each update, give the person the JSON to keep in their state pack and reload it at the start of the next chat.
- Look up by `dedupe_key` before adding a row so repeats update instead of duplicating.
- Never store passwords; only `account_secret_name`.
- On a phone, offer the short table in chat as well.
