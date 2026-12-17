# End-to-end report

Date: 2026-12-16. Synthetic persona only: Lena Marchetti (examples/demo-persona-lab), a new medical lab assistant in Hamilton, Ontario. Every name, address, phone and email in her answers is invented.

## How it was run

- A fresh `git clone` per loop into a scratch folder. The person's side was played turn by turn with headless Claude Code (`claude -p`, then `--resume` on the same session), working folder = the clone.
- The settings let it edit files only inside the clone. The callback CLI was allowed. `schedule install --yes`, `notify --test`, `outreach send`, `fill run`, launchctl, crontab, curl and web tools were denied. There were no logins, no browser, and no email or notifications.
- The live web was read only by the engine's own polite client: Job Bank, CharityVillage, an employer list (Dynacare on Jobvite; LifeLabs answered 403 and was marked blocked; Hamilton Health Sciences on Taleo is by hand), and the BC Public Service portal in loop 1 (a bug, fixed).
- The guidance level was step by step for everything.
- Loop 1 was the full run (31 turns and a second session). Loops 2 and 3 reran the failing steps in fresh clones with the onboarded `me/` copied in and the results cleared.

## Results

| # | Step | Loop 1 | Loop 2 | Loop 3 | Final |
|---|---|---|---|---|---|
| 1 | Comfort level asked first | pass | - | - | pass |
| 2 | Capability card | pass | - | - | pass |
| 3 | Permission table, one level at a time | pass | - | - | pass |
| 4 | Question bank blocks | pass | - | - | pass |
| 5 | Files written to me/ after each block ("Saved to ..." after the write) | pass | - | - | pass |
| 6 | Plain style, no emoji | fail (warning emoji twice) | pass | pass | pass |
| 7 | Live search, 2-3 real sources, polite | fail (BC portal for an Ontario person; 27 Job Bank calls; over 10 minutes) | pass | pass | pass |
| 8 | Scoring and top 10 table | fail (0 kept: "lab assistant" missed "Laboratory Assistant", one-string city list, hourly floor compared to yearly pay) | fail (overnight and team lead roles ranked high, posting pay unread, certificate "not in record") | pass (2 roles is all the live market had) | pass |
| 9 | Tailor: PDF, claims table, ATS gate | fail (claims flagged "would"; 100-word cover; the agent hand-edited the cover and left a stale PDF) | pass | pass, engine letter used as is | pass |
| 10 | Tracker row | pass | pass | pass | pass |
| 11 | Dashboard renders | pass | - | pass | pass |
| 12 | Apply sheet and walk-in kit (non-online route) | fail (said "calling about"; sheet said Route: online) | pass | - | pass |
| 13 | Notify digest dry run | fail (no dry-run flag, raw JSON output) | pass | pass | pass |
| 14 | Schedule install dry run (nothing installed) | fail (no dry-run flag; `--yes` skipped the L5 check) | pass | pass | pass |
| 15 | Second session resumes from files | pass | - | pass | pass |

## Fixed (in the original repo)

- **Search:**
  - Job Bank is read with its province filter, once per province (27 calls became 3), and its posting pages are read.
  - Regions come from the places the person named, so other provinces' portals are skipped.
  - Requisition numbers are removed from titles.
  - `employers pull` reads the full posting for roles whose titles fit.
  - `tailor` reads the posting itself when the search kept none.
- **Scoring:**
  - Hourly pay floors are converted to yearly.
  - One place entry can hold several cities.
  - Title variants match: lab and laboratory, aide and assistant.
  - Pay and overnight hours are read from the posting text.
  - Education certificates count as credentials.
  - Blank level rows in the policy template no longer hide the pack's level words.
  - "no overnights" reads as no.
- **YAML:** ON (Ontario) and NO (Norway) stay text with PyYAML and with the built-in reader.
- **Documents:**
  - The claims check accepts boilerplate words and the plural forms of record words. The ATS check also accepts plural forms.
  - The must-haves line splits backed from unbacked.
  - The cover letter uses the person's own summary, proudest-of and how-I-work lines.
  - New command: `tailor <id> --cover-edited` checks an edited `cover.md` again and remakes its files. It deletes a stale cover PDF when the check fails.
- **Routes:** the walk-in intro says "I'm here about". The apply sheet names the chosen route and gives steps for that route.
- **Status, digest and alerts:**
  - A pack that fails its checks shows as Needs you, not Ready to send.
  - The digest shows the tracker number, counts setup answers left blank, skips roles already in progress, and uses singular and plural correctly.
- **Dry runs and safety:**
  - New flags: `notify --dry-run` and `schedule install --dry-run`.
  - `schedule install` now needs L5 and `--yes`.
- **Wording:** "1 minute" in the setup guide. CORE.md says no emoji.
- **Tests:** 14 new unit tests in tests/unit/test_e2e_fixes.py.

## Remaining gaps

These are also listed in notes/KNOWN-GAPS.md.

- **Shift days:** posted shift days are not checked against the person's day-by-day availability.
- **Overnight roles:** they are flagged, not dropped.
- **Places:** suburbs and metro areas are not known.
- **Sources:**
  - Find a Job (UK) answered 503 from outside the UK.
  - Taleo (Hamilton Health Sciences) is by hand.
  - One employer careers URL in the list was a 404 and needs a fix by hand.
- **Saving answers:** there is no engine command to save a single answer. Agents edit me/ with their file tools.
- **Sleep:** a laptop that sleeps during a search pauses it. Loop 1 lost about 20 minutes this way, and the network dropped for one source.
