# 15 Daily loop (/daily)

## Goal
One command that runs the day.

## Inputs
- Everything set up in onboarding.

## Steps
**Engine.** `python3 -m callback daily [--packs N]` runs search, score, optional packs, digest and dashboard. It never submits. If Python cannot run here, do the steps below by hand; the result is the same files.

1. Load state (files or the state pack). Check the kill switch.
2. Inbox sweep (L3): confirmations, replies, codes.
3. Search new roles since the last run (/search), score (/score).
4. Show the day's top roles; ask which to do (or use their standing rule).
5. Prepare each chosen role: research, tailor (claims and ATS checks), answers, route (/fill).
6. Follow-ups due: drafts.
7. Print /status.
8. End-of-day: remind them of anything waiting on Submit.

## Outputs
- Prepared applications, drafts, an updated tracker, the status table.

## Minimal vs Full
- **Minimal (L0):** the person pastes new postings and replies; the rest runs in chat.
- **Full (L5):** steps 2 and 3 run on a timer; the person opens to a ready queue.

## Rules that apply
- All of RULES.md. Talk at the person's guidance level (ONBOARDING.md).
