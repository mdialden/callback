# Scripts (optional speed-ups)

Everything works without scripts: the playbooks describe each step for the AI to do by hand. Scripts make the same steps faster and deterministic. Stdlib Python only unless noted.

| Script | State | Does |
|---|---|---|
| build_adapters.py | done | Builds every harness adapter from COMMANDS.md |
| build_starter.py | done | Builds and rechecks the starter list of employer boards in packs/employers/ (needs python-jobspy to collect) |
| build_places.py | done | Rebuilds the town positions in packs/places/ from Wikidata (public domain) |
| ats_check.py | partial (P3) | ATS check, playbook 04: structure score on HTML works now; PDF parse test needs pdftotext; keyword coverage report |
| sources/ | P3 | Public ATS APIs, boards, government banks, ATS detection, polite HTTP (1 request/second per host, blocked = not retried) |
| score.py, select.py | P3 | Scoring and selection from policy.yaml |
| answers.py | P3 | Deterministic answer bank with the negation table and tests |
| claims.py | P3 | Claims check driven by facts.yaml |
| ledger/ | P3 | Tracker adapters (CSV, SQLite, Sheets, Notion) with safe upserts on dedupe_key |
| tabs_cdp | P4 | Browser tab filler with a refuse-to-submit guard and generate-and-store-password |
| inbox.py | P4 | Read-only inbox sync |
| notify.py, measure.py, schedule/ | P5 | Alerts, reply-rate report, per-OS schedulers with kill switch |
