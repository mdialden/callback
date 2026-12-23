# Known gaps

What is not built or not proven yet. Remove a line when it is fixed.

## Not live-tested
- One live end-to-end run so far (tests/E2E-REPORT.md): onboarding, Job Bank, CharityVillage, an employer list (Jobvite read; one 403 marked blocked), tailor, kits, dry runs.
- Whole conversations: `python3 tests/e2e/session.py a|b|c|d` puts a fresh copy into a real Claude Code session on a Mac, with a second Claude as the person, and grades the files that are left, not the words. a: install, jobs, timer. b: email, briefing, follow-up. c: apply on local forms. d: a difficult person. Not covered by it: a person at a visible browser window, the permission boxes themselves, the multiple-choice questions of the interactive app, a real mailbox, the briefing written by Claude on the timer, Codex and Gemini CLI, Windows and Linux. The played person has no eyes: what it says about a page is made up.
- "Follow up with them" opens the draft in the person's own mail in the browser. Proved up to the link that is opened; Gmail's and Outlook's compose pages themselves were not opened, and very long drafts are not tested.
- Which of two places counts is read from the shape of the field: in a list one near place is enough, before a bracket the main place decides, and anything else ("Kauai, HI - Phoenix, AZ") is kept with "check where the work is" as its first reason. Not told apart: a place without a state or a known town before a bracket, "Kauai (Phoenix, AZ)", looks the same as a site name, "Saint Example Hospital (Phoenix, AZ)", and passes. Lists joined only by commas ("Seattle, Phoenix, Denver") are still judged by the first town.
- When the search moves, only untouched picks step aside (`outside_area`). Picks whose documents the timer already made count as worked on and stay open. Picks that come back are open in the tracker, but the list of the day (`todays_jobs`, the matches on the dashboard) shows only what the newest scoring picked.
- One live form fill (tests/LIVE-FILL-REPORT.md): a Greenhouse hosted board, Just Submit. Workday, Lever, Jobvite, iCIMS and Indeed are covered by fixtures and the porting notes only; `fill secret`, `fill nav` and `fill indeed-check` are not live-tested.
- `callback apply` was run on five real employer forms on 2026-12-22 (`tests/live_forms/`), one each on Greenhouse (inside the employer's own page), Ashby, Teamtailor, Pinpoint and BambooHR, with a made-up person, behind a fence that stops every submission; nothing was sent. First run, as it was: two of the five forms were filled at all (14 of 29 questions right, 6 wrong), two were not opened, and one was called "Just Submit" while only the posting was open. After fixing the causes, on the same forms: Greenhouse 15 right and 4 rightly left, Ashby 10 and 1, Teamtailor 11 and 2, Pinpoint 18 and 4, none wrong. These are reruns on the forms the fixes were made for, not a test on unseen forms.
- BambooHR is not proved to the end: its one fill got 13 of 19 right, 3 rightly left, 2 dropdowns missed and words typed into a date box. The fixes are tested on a local page only: the three openings allowed for that form were used, and it shows a reCAPTCHA box (never touched) from the start. Also proved on a local page only, because they were written after the last real fill of the form that showed them: telling a site again when it missed the resume while loading (once on Greenhouse: the report said attached, the site had not taken it), and keeping an uploaded file in the report after its upload box is gone (Pinpoint: attached on the page, missing from the report). Written answers in these runs were test sentences given by the tester, so the count shows that they were typed, not that they were good.
- Not proved on real forms: pressing Submit and what follows it, multi-page forms, accounts, a visible browser, the person's own AI (the test answered from the session), a cover letter upload, forms in other languages than English. A dropdown under a cookie window is not filled: the person is asked to close the window. Checked again and again on local copies of the main form systems (`tests/apply_bench/`), which are simplified: real pages have more scripts, slower lists and their own surprises. Fourteen roles, two made-up people, 157 fields; the expected answers were written first. First run: 123 right, 27 rightly blank, 4 wrongly blank, 3 wrong. After fixing the causes, on the same forms: 129, 27, 1 and 0. The second result is not a test on unseen forms.
- Questions that ask the person to certify something are left as the person's click. "Do you hold an EPA 608 certification?" is a fact: it is answered from the record when the certificate is there, confirmed and not expired, and asked otherwise.
- The visible browser was not watched in the bench: it ran headless, with the same code for filling. Windows and Linux were not run.
- Signing in (`callback apply --sign-in`), Workday accounts and a real confirmation page are not live-tested. Confirmation wordings in other languages than English are not recognised: the person's word is used then.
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
- `callback apply` opens each form in a window of its own: Chrome runs a tab hidden behind another at the lowest priority, and on a busy computer such a form took minutes.
- An answer the AI in the session sends back without `from` counts as the person's own word. The playbook says so; the code cannot tell who typed it.
- Self-ID wordings the answer bank does not recognise get the decline option from the live pass when the page has one; any other self-ID answer is set by the agent with `fill set`.
- Indeed resume swap: only a check (`fill indeed-check`); swapping through the file input is by hand.
- Account creation inside the tabs method relies on the existing engine step; creating the account is often the person's click (consent box).
- Workday: school and field of study are typed only when they are plain text boxes; a search box (prompt) is left for the person. Languages, websites and skills sections are not filled from the record.
- Live answers: proved with Claude Code (`claude -p`) on the local forms; `codex exec` and `gemini -p` are from their documentation only.

## Cleanups
- `profile.parse_record` does not read "Equipment and systems" lines as tools; `build.py` works around it.
- `claims.py` false positives (trailing period on words, a diploma read as a school) are worked around in `build.py`.
- Self-ID with the `pick_nearest` rule goes to the person instead of picking.
- CORE.md and the chat adapters are near their size limits; additions need trims elsewhere.
