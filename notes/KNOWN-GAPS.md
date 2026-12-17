# Known gaps

What is not built or not proven yet. Remove a line when it is fixed.

## Not live-tested
- All unit tests are offline. No live search or form fill has run since the v2 integration.
- Source adapters checked live: 8. Fixture-only: Personio, JazzHR, Breezy, Pinpoint, UKG, ADP.
- Tested only through fakes: the weasyprint PDF route, openpyxl, the 1Password and Bitwarden CLIs, systemd, Task Scheduler.

## Limits by design
- Dayforce, Taleo, SuccessFactors and Oracle are by hand only. Australia has no public government feed.
- Job Bank's city filter is left to the scorer.
- Tracker: no `selected_at` column (earlier picks come from `me/runs/*/selected.json`). Remote tracker copies receive changes; nothing syncs back.

## Not built
- Gmail sign-in (the person supplies a token or an IMAP app password).
- Calendar booking.
- AI answers for unknown live form questions (they go to Needs you).
- Form fields in cross-origin or nested iframes and shadow DOM, beyond the known job systems.

## Cleanups
- `profile.parse_record` does not read "Equipment and systems" lines as tools; `build.py` works around it.
- `claims.py` false positives (trailing period on words, a diploma read as a school) are worked around in `build.py`.
- Self-ID with the `pick_nearest` rule goes to the person instead of picking.
- CORE.md and the chat adapters are near their size limits; additions need trims elsewhere.
