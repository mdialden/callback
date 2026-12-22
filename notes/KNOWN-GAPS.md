# Known gaps

What is not built or not proven yet. Remove a line when it is fixed.

## Not live-tested
- One live end-to-end run so far (tests/E2E-REPORT.md): onboarding, Job Bank, CharityVillage, an employer list (Jobvite read; one 403 marked blocked), tailor, kits, dry runs.
- One live form fill (tests/LIVE-FILL-REPORT.md): a Greenhouse hosted board, Just Submit. Ashby, Workday, Lever, Jobvite, iCIMS and Indeed are covered by fixtures and the porting notes only; `fill secret`, `fill nav` and `fill indeed-check` are not live-tested.
- Source adapters checked live: 8. Also read live on 2026-12-21 while building the starter list: Workday, Oracle, ADP, UKG, SmartRecruiters, JazzHR, BambooHR, Breezy, NEOGOV, Pinpoint, Lever, Ashby, Teamtailor, Recruitee, Workable, Personio, Paylocity.
- Tested only through fakes: the weasyprint PDF route, openpyxl, the 1Password and Bitwarden CLIs, systemd, Task Scheduler.

- Email: the app-password route is proved against a local mail server, not against Gmail, Yahoo, AOL, Apple, Fastmail, Zoho, GMX or Proton. The Google and Microsoft sign-ins are tested with stand-ins only; Google does not say in words that its Personal mode allows `gmail.readonly`.
- Password store: macOS Keychain is proved (also from launchd). Windows Credential Manager and Linux Secret Service are written from their documentation and not run. The same holds for the hidden windows on Windows and Linux.
- MCP: proved with Claude Code on a Mac and with protocol tests. `scripts/mcp-wait.ps1`, and `.mcp.json` starting `scripts\cb.cmd` on Windows, are not run. `connect ai` is tested on files, not in Codex, Gemini CLI, Cursor or the Claude desktop app themselves.
- Phone, Slack, Discord and Telegram alerts are tested with stand-ins only.

## Limits by design
- Outlook.com has no app passwords any more, so the easy way on a timer is a redirect rule to a Gmail address. A public Microsoft client ID registered once by the project (no secret) would make it a two-minute sign-in.
- Unattended writing uses Claude Code or the person's own command only: Codex and Gemini CLI document no switch that turns all of their tools off. With those the briefing and drafts are the plain version.
- Job email is sorted by English rules. In other languages most mail is sorted as "other".
- A follow-up is sent as a new message, not inside the old email conversation.
- Taleo and SuccessFactors are by hand only. Dayforce is read only with `employers pull --browser` (headless Chrome, tested on a synthetic portal, not live). Wellfound, Built In, YC jobs and Superpath parsers follow their page data as seen when ported (tested on synthetic pages, not checked live from Callback); Wellfound often refuses automated readers, which shows as blocked. YC role pages cover a fixed set of role kinds; applying there needs a YC account. Handshake (no public listing without sign-in), Work at a Startup and other sign-in boards stay by hand. Signal feeds default to two public startup-news feeds; company names come from headlines and can be wrong. Australia has no public government feed.
- Job Bank's city filter is left to the scorer; Job Bank is searched once per province.
- Routing by form system is from the porting notes; the page-marker check (Turnstile, hCaptcha) runs only when `fill tab` has the page open, not before `fill run` opens anything. The Job Bank stager is tested with fixtures and fakes, not live.
- Find a Job (UK) answered 503 from outside the UK during the E2E run; not checked from inside the UK.
- Measure counts tracker rows only: outreach messages and referral asks are not part of the reply rates. Route is read from `submitted_via` and the apply link; rows with neither show as not set.
- Tracker: no `selected_at` column (earlier picks come from `me/runs/*/selected.json`). Remote tracker copies receive changes; nothing syncs back.

## Not built
- Day-by-day availability against posted shift days (a Sunday 7 am shift for someone free Sundays after noon is not flagged). Overnight hours are flagged, not dropped.
- Distance is a straight line between town centres, not travel time. A place that is not on the map is kept only when it is in the same state or province, and says the distance is not known.
- Title matching knows the equal job titles listed in `callback/titles.py`. Work outside that list relies on the person's own titles and their profession pack.
- The starter employer list comes from employers seen on Indeed in 38 cities, so smaller towns start with fewer. The list grows from the person's own searches.
- Many employers use systems with no public feed (Taleo, SuccessFactors, Dayforce, Paycom, Avature). They are remembered as "none" and seen only through job boards.
- No engine command to write one answer into me/ files; agents edit the YAML with their file tools.
- Calendar booking.
- Shadow DOM fields, and out-of-process iframes nested inside another out-of-process iframe (one level is handled).
- The answer bank reads a phone "Country" code dropdown as an address question (it is usually preset; the dump shows its value).
- Self-ID wordings the answer bank does not recognise get the decline option from the live pass when the page has one; any other self-ID answer is set by the agent with `fill set`.
- Indeed resume swap: only a check (`fill indeed-check`); swapping through the file input is by hand.
- Account creation inside the tabs method relies on the existing engine step; creating the account is often the person's click (consent box).
- Workday: school and field of study are typed only when they are plain text boxes; a search box (prompt) is left for the person. Languages, websites and skills sections are not filled from the record.
- Live answers: the headless AI call is tested with a fake command only; which CLIs and flags work is from their documentation (Claude Code `-p`, `codex exec`, `gemini -p`).

## Cleanups
- `profile.parse_record` does not read "Equipment and systems" lines as tools; `build.py` works around it.
- `claims.py` false positives (trailing period on words, a diploma read as a school) are worked around in `build.py`.
- Self-ID with the `pick_nearest` rule goes to the person instead of picking.
- CORE.md and the chat adapters are near their size limits; additions need trims elsewhere.
