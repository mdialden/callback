# 10 Email (/inbox)

## Goal
Use the job inbox to prove applications, catch replies fast, fetch login codes, and draft follow-ups.

## Inputs
- L3 email access (read; drafts optional). Tracker.

## Steps
**Engine.** `python3 -m callback inbox [--source files|imap|gmail]` reads job email read-only, matches it to tracker rows with evidence and moves status forward on clear language only; `inbox codes` shows login codes from the last minutes for a form the person has open. If Python cannot run here, do the steps below by hand; the result is the same files.

1. **Set up at their guidance level:** connect the inbox through the tool's connector or an app password. Recommend a label or filter for job mail, and limit reading to it where possible.
2. **Confirmations:** match "application received" emails to tracker rows by employer domain or name plus job title. Set `confirmed`, `evidence_kind: email`, and the message reference.
3. **Replies:** sort into interview request, request for information, assessment, rejection, auto-reply, other. Hand to /replies.
4. **Login codes:** when a form sends a one-time code, read it only for an application the person approved, and only while filling.
5. **Follow-ups due:** draft a short follow-up for each application 7 days old with no reply. Drafts only.
6. **Apply-by-email roles:** a role whose apply route is an email (for example a Job Bank posting read by `fill jobbank`) gets its application email drafted by `fill kit <id>` (resume and cover attached). Drafts only: the person sends it, or approves it for sending.
7. **Evening sweep:** run steps 2 and 3 each evening if /schedule is on.

## Outputs
- Tracker updates, sorted replies, follow-up drafts.

## Minimal vs Full
- **Minimal:** the person forwards or pastes confirmation emails; the AI updates the tracker.
- **Full (L3):** automatic sync and drafting.

## Rules that apply
- Sends (RULES.md): drafts only; sending needs their yes.
- Privacy: read only job mail where the tool allows; never quote unrelated mail.
- Talk at the person's guidance level (ONBOARDING.md).
