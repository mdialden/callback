## Block 7. Tracker

> Say first: Step 9 of 14, about 2 minutes (about 15 minutes left in setup).

- Where do you want to track your applications? The choices here are: <list only what this tool supports, from: Google Sheets, Excel, Notion, Airtable, a chat artifact, a CSV file, a table in this chat>.

Recommend the one that fits their device and level, in one line, then set it up with these columns: id, company, title, url, apply route, source, location, mode, pay, fit score, tier, status, submitted date, verified, proof, follow-up date, reply, needs you, notes.

Saves to: `me/answers.yaml` tracker (csv, sqlite, excel, sheets, notion, airtable or artifact) and tracker_settings (names and environment variable names only, never tokens). The rows live in `me/tracker.csv`; `python3 -m callback track sync` mirrors them.
