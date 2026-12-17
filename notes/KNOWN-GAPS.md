# Known gaps

What is not built or not proven yet. Remove a line when it is fixed.

## Not live-tested
- One live end-to-end run so far (tests/E2E-REPORT.md): onboarding, Job Bank, CharityVillage, an employer list (Jobvite read; one 403 marked blocked), tailor, kits, dry runs.
- One live form fill (tests/LIVE-FILL-REPORT.md): a Greenhouse hosted board, Just Submit. Ashby, Workday, Lever, Jobvite, iCIMS and Indeed are covered by fixtures and the porting notes only; `fill secret`, `fill nav` and `fill indeed-check` are not live-tested.
- Source adapters checked live: 8. Fixture-only: Personio, JazzHR, Breezy, Pinpoint, UKG, ADP.
- Tested only through fakes: the weasyprint PDF route, openpyxl, the 1Password and Bitwarden CLIs, systemd, Task Scheduler.

## Limits by design
- Dayforce, Taleo, SuccessFactors and Oracle are by hand only. Australia has no public government feed.
- Job Bank's city filter is left to the scorer; Job Bank is searched once per province.
- Find a Job (UK) answered 503 from outside the UK during the E2E run; not checked from inside the UK.
- Tracker: no `selected_at` column (earlier picks come from `me/runs/*/selected.json`). Remote tracker copies receive changes; nothing syncs back.

## Not built
- Day-by-day availability against posted shift days (a Sunday 7 am shift for someone free Sundays after noon is not flagged). Overnight hours are flagged, not dropped.
- A city's suburbs or metro area are not known: list each city the person will travel to (Greater Toronto does not cover Mississauga).
- No engine command to write one answer into me/ files; agents edit the YAML with their file tools.
- Gmail sign-in (the person supplies a token or an IMAP app password).
- Calendar booking.
- AI answers for unknown live form questions (they go to Needs you).
- Shadow DOM fields, and out-of-process iframes nested inside another out-of-process iframe (one level is handled).
- The answer bank reads a phone "Country" code dropdown as an address question (it is usually preset; the dump shows its value).
- Self-ID answers in `me/answers.yaml` are not yet used by `fill tab` for every wording; the agent sets them with `fill set`.
- Indeed resume swap: only a check (`fill indeed-check`); swapping through the file input is by hand.
- Account creation inside the tabs method relies on the existing engine step; creating the account is often the person's click (consent box).

## Cleanups
- `profile.parse_record` does not read "Equipment and systems" lines as tools; `build.py` works around it.
- `claims.py` false positives (trailing period on words, a diploma read as a school) are worked around in `build.py`.
- Self-ID with the `pick_nearest` rule goes to the person instead of picking.
- CORE.md and the chat adapters are near their size limits; additions need trims elsewhere.
