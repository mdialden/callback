# 13 Schedule (/schedule)

## Goal
Run the daily work on a timer so roles are found and prepared before the person sits down.

## Inputs
- L5 consent. The tool's scheduler: launchd (Mac), cron (Linux), Task Scheduler (Windows), or a cloud agent or scheduled task in the AI tool.

## Steps
**Engine.** `callback schedule plan` shows what would run in plain words; `schedule install --dry-run` lists the files and commands without changing anything; `schedule install --yes` (after their yes; `--hour 8 --minute 30` for another time, `--evening 18:00` or `--evening off`) sets it up with launchd, systemd, cron or Task Scheduler and asks the computer for one real run at once; `callback next` says whether that run worked; `schedule status`, `stop` (kill switch) and `start`. Scheduled runs never fill forms or submit. If Callback cannot run here, do the steps below by hand; the result is the same files.

1. Explain at their guidance level what will run and when. Get a yes.
2. What a run does, each part by itself and with its own time limit, so one broken part does not stop the rest:
   - Morning: search, score, read job email (when connected), prepare documents for the best three new roles, draft follow-ups and replies, write me/briefing/<date>.md, one alert.
   - Evening (on when email is connected): read job email, drafts, refresh the briefing, alert only when an employer needs an answer.
   - Their own AI (Claude Code, run without tools) adds short sentences to the briefing and improves drafts, at most 4 calls a run. Code checks each one against the tracker, the search and the email. Without it the briefing is complete too, in plain lines.
3. Create the kill switch: a file (such as `me/CALLBACK-OFF`) that every job checks first and stops on.
4. If the computer was asleep or off, the run happens later the same day, once. If the Callback folder was moved, `callback repair` points the timer at the new place. On a Mac, keep the folder out of Desktop, Documents, Downloads and Apple's online drive: programs that run by themselves may not open those.
5. Log each run with counts and errors; alert on failure.
6. Show how to pause, change times, and remove every job.

## Outputs
- Scheduled jobs, kill switch, run log.

## Minimal vs Full
- **Minimal:** the person says "run today" (or /daily) each morning.
- **Full (L5):** unattended runs.

## Rules that apply
- Scheduled jobs never submit, never send unapproved messages, never solve bot checks.
- Pacing and caps hold unattended.
- Talk at the person's guidance level (ONBOARDING.md).
