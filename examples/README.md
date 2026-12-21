# Examples (synthetic)

Every person, employer, school, number and contact detail in this folder is invented for testing. None of it describes a real person. Emails use example.com and phone numbers use reserved fictional ranges.

| Folder | Person | Field | Country | Starting point |
|---|---|---|---|---|
| demo-persona-lab | Lena Marchetti | Medical lab assistant, new graduate | Canada (Ontario) | Short resume |
| demo-persona-marketing | Jordan Pike | Marketing operations, 6 years | United States (Colorado) | Full resume and LinkedIn |
| demo-persona-warehouse | Tomasz Wren | Warehouse team lead | United Kingdom (Greater Manchester) | No resume; described work out loud |
| demo-persona-trades | Dale Ferrow | HVAC and building maintenance | United States (Ohio) | Record only; used to test the search |
| demo-persona-care | Priya Nandlal | Aged and disability support work | Australia (Queensland) | Record only; used to test the search |
| demo-persona-retail | Cole Abernathy-Ruiz | Cashier and store work | Canada (British Columbia) | Record only; used to test the search |

Each folder is a complete `me/` folder: record, answers, policy, search settings, facts, progress, tracker with a few applications at different stages, and an employer list. Point the engine at one to see every command working without touching your own files:

```
CALLBACK_ME=examples/demo-persona-lab python3 -m callback status
CALLBACK_ME=examples/demo-persona-marketing python3 -m callback card
CALLBACK_ME=examples/demo-persona-warehouse python3 -m callback setup
```

The lab persona has finished onboarding and is at step by step guidance; the marketing persona uses just do it; the warehouse persona is part way through onboarding. Commands that write (dashboard, search, tailor) write into the folder you point at, so copy it somewhere first if you want to keep it clean.

Also use them to test onboarding (P1 acceptance: a new persona finishes onboarding in 25 minutes or less), the claims check, and the ATS check (`python3 scripts/ats_check.py examples/demo-persona-lab/resume.html`).
