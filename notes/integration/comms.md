# Integration: comms (inbox, notify, schedule, outreach)

Owner files: callback/inbox.py, callback/notify.py, callback/schedule.py, callback/outreach.py.
Tests: tests/unit/test_comms.py (59 tests, offline). One edit in tests/unit/test_inbox_notify_schedule_outreach.py:
test_outreach_rules now passes a fixed weekday clock, because outreach now only sends Monday to Friday 09:00-17:00 by default.

All old function names and signatures the CLI uses still work. Changes below are additions.

## callback/cli.py

inbox
- `--follow-days N` (default preferences.follow_up_days or 7) -> `inbox.sync(msgs, tracker, follow_days=N)`.
- `--query TEXT` for gmail -> `inbox.from_gmail(days, query=TEXT)`; `--folder` for imap -> `inbox.from_imap(days, folder=...)`.
- After sync, when scheduled or when alert channels are set: `notify.alert_replies(res, notify.channels_from(prof.answers), quiet=prefs.get("quiet_hours"))`.
- Table columns: add ("Match", "match") and ("Do next", "action"). Results also carry "changed" and "why".
- `inbox codes [--minutes 15] [--from ats]` -> `inbox.recent_codes(msgs, within_minutes, sender_hint)` (for /fill while a tab is open).

notify
- Default channels: replace the `alert_channels` lookups in cmd_notify and cmd_daily with `notify.channels_from(prof.answers)`
  (reads preferences.alert_channel from the template, text or list, aliases like "phone push").
- `notify --test` -> `notify.send_test(channels)`; `notify --status` -> `notify.setup_status()` (names only, never values).
- Pass `quiet=prefs.get("quiet_hours")` to notify.send in cmd_daily.
- cmd_digest: `notify.digest(rows, matches, replies=None, guidance=prof.guidance)` (step_by_step adds a plain line per section,
  just_do_it is terse). New section "Closing soon" (closes_at within 3 days).

schedule
- actions: add `status` -> `schedule.status()`; `--evening HH:MM` -> `install(..., evening=(h, m))`;
  `--outreach HH:MM` (only after the person opts in) -> `install(..., outreach=(h, m))`; `--kind launchd|systemd|cron|schtasks`.
- plan: print `schedule.explain(p, prof.guidance)` before the file content.
- Timers now call `python -m callback.schedule run <job>` (kill switch check, allow-list, CALLBACK_SCHEDULED=1, log at
  me/runs/schedule.log with rotation). The evening job reads CALLBACK_INBOX_SOURCE (files|imap|gmail).
- cmd_fill (and any submit/accept path) should refuse when `schedule.is_scheduled()` is true.

outreach
- actions: add `edit <id> --body/--subject` -> `outreach.edit`, `drop <ids>` -> `outreach.drop`, `summary` -> `outreach.summary()`.
- `--kind` on draft (message, follow_up, connect) for per-kind caps like `email.follow_up`.
- run(): unchanged call; optional `clock=` and `senders={"linkedin": fn}`. No LinkedIn sender exists in the engine; a browser
  helper must raise `outreach.OutreachWarning` on any limit, CAPTCHA or restriction notice.

## callback/tools.py (owned by someone else)
- `sort_replies` should delegate to `inbox.sort_replies(messages)` and drop its own REPLY_ACTIONS. Until then, `inbox.classify()`
  keeps the old kinds (request and auto_reply fold into "other") so tools.sort_replies does not break.

## templates (shared)
- templates/policy.yaml outreach: add `days: [mon, tue, wed, thu, fri]`, `timezone:` and a comment that `hours` is "09:00-17:00";
  daily_caps example `{email: 10, email.follow_up: 5, linkedin: 0}`.
- templates/answers.yaml preferences: add `quiet_hours:` ("21:00-07:00") and `inbox_source:` (files | imap | gmail);
  `permissions.linkedin_risk_accepted:` (blank; LinkedIn sending also needs a cap above 0).

## COMMANDS.md / playbooks
- /inbox: mention request and auto-reply kinds, the evidence column, and that each message applies once (me/runs/inbox-seen.json).
- /schedule: evening sweep, systemd timers on Linux, `python -m callback.schedule status`.
- Secrets list for setup: CALLBACK_IMAP_USER/PASSWORD/HOST/PORT, CALLBACK_GMAIL_TOKEN, CALLBACK_NTFY_TOPIC/SERVER/TOKEN,
  CALLBACK_SMTP_HOST/USER/PASSWORD/TO/PORT/FROM, CALLBACK_SLACK_WEBHOOK, CALLBACK_DISCORD_WEBHOOK,
  CALLBACK_TELEGRAM_TOKEN/CHAT_ID. Environment or OS keychain (optional `keyring` package, service "callback").

## Known gaps
- No OAuth flow for Gmail: the person supplies an access token (or uses IMAP with an app password). Outlook/Microsoft 365
  accounts that disallow app passwords need IMAP OAuth, not built.
- Apple mail is not in the provider presets (set CALLBACK_IMAP_HOST to its IMAP host).
- No calendar booking for interviews; no follow-up draft writer here (drafts come from tools or the AI, queued with outreach.add_draft).
- Windows Task Scheduler and systemd paths are tested only through fakes.
