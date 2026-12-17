# 13 Schedule (/schedule)

## Goal
Run the daily work on a timer so roles are found and prepared before the person sits down.

## Inputs
- L5 consent. The tool's scheduler: launchd (Mac), cron (Linux), Task Scheduler (Windows), or a cloud agent or scheduled task in the AI tool.

## Steps
1. Explain at their guidance level what will run and when. Get a yes.
2. Set up jobs (times from onboarding):
   - Morning: search, score, prepare packs for top roles.
   - After that: notify with the digest.
   - Evening: confirmation and reply sweep (L3).
3. Create the kill switch: a file (such as `data/CALLBACK-OFF`) that every job checks first and stops on.
4. Log each run with counts and errors; alert on failure.
5. Show how to pause, change times, and remove every job.

## Outputs
- Scheduled jobs, kill switch, run log.

## Minimal vs Full
- **Minimal:** the person says "run today" (or /daily) each morning.
- **Full (L5):** unattended runs.

## Rules that apply
- Scheduled jobs never submit, never send unapproved messages, never solve bot checks.
- Pacing and caps hold unattended.
- Talk at the person's guidance level (ONBOARDING.md).
