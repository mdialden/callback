# 12 Outreach (/outreach)

## Goal
Reach hiring managers, recruiters and owners directly, in the person's voice, only from a list they approved.

## Inputs
- Applied or shortlisted roles, research briefs, the record.
- Channel consent: email, LinkedIn (L5 with written risk acceptance), or drafts only.

## Steps
**Engine.** `callback outreach list|draft|edit|approve|drop|summary`; `outreach open <#>` shows an approved one in the person's own mail, filled in; they press Send, then `outreach sent <#>`. With a mail server set up (`CALLBACK_SMTP_*`), `outreach send --go` sends at most one approved item, inside hours and caps. Without `--go` it is a dry run. Employers from `employers signals` (funding, new office, fast growth; no posting yet) are good first names for a draft; say what the signal was. If Callback cannot run here, do the steps below by hand; the result is the same files.

1. **Find the right person** for each role: hiring manager, team lead, owner of a small business, recruiter. Cite where the name came from.
2. **Draft** a short message: who they are, the role, one proof from the record, one true line about the employer, a plain ask. No claims beyond the record. Run the claims check.
3. **Queue** every draft for the person's review. They approve, edit or drop each one.
4. **Send** only approved messages:
   - Daily caps (per platform and per message type) from `policy.yaml`.
   - 8 to 25 minutes between sends, working hours only.
   - Any warning, limit or CAPTCHA writes the kill switch and stops all sending on that platform.
5. **Track** acceptances and replies; one or two polite follow-ups at most; withdraw unanswered connection requests after 21 days.
6. For small local employers, a visit or phone call often beats a message; offer the walk-in kit from /fill.

## Outputs
- Approved queue, sent log, reply log.

## Minimal vs Full
- **Minimal:** drafts to copy and send themselves.
- **Full (L5):** sending from the approved queue within caps, tracking replies.

## Rules that apply
- Sends (RULES.md): approved list only, spaced, kill switch.
- LinkedIn sending needs written acceptance of the account risk.
- Facts only. Talk at the person's guidance level (ONBOARDING.md).
