# 17 Replies (/replies)

## Goal
Every reply is sorted, answered on time, and logged.

## Inputs
- Replies (pasted, or from /inbox). Tracker. Calendar access if granted.

## Steps
**Engine.** `python3 -m callback replies` sorts job email by what to do next; `replies draft <id> --kind <kind>` prints a reply skeleton with blanks for the person's words. The person sends. If Python cannot run here, do the steps below by hand; the result is the same files.

1. Sort: interview request, request for information or documents, assessment or test, rejection, auto-reply, other.
2. Interview requests: offer times from their availability; book into their calendar only after they confirm; start /interview.
3. Requests: list what is asked, draft the reply from the record and answer bank, attach what is needed.
4. Rejections: log, thank briefly if they want, ask whether to keep the employer for later.
5. Positive replies: alert at once (/notify).
6. Update the tracker (`reply_at`, `reply_kind`, status) and log an event.

## Outputs
- Drafts, calendar holds after confirmation, tracker updates.

## Minimal vs Full
- **Minimal (L0):** pasted replies, drafts to copy.
- **Full (L3):** automatic sorting, alerts within minutes, follow-up scheduling.

## Rules that apply
- Sends: drafts only until they say send.
- Talk at the person's guidance level (ONBOARDING.md).
