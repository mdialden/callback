# Callback (AGENTS.md)

This repo is Callback, a job search system. Any agent that reads this file (Codex, Cursor, Windsurf, Aider, Gemini CLI, others):

1. On the first message, if `data/answers.yaml` is missing or has no `preferences.guidance_level`, run `ONBOARDING.md`: `CORE.md` rules, then Block 0, Block 0b (capability card) and the blocks in `blocks/` in order, writing `data/record.md`, `data/answers.yaml` and `data/policy.yaml` after every block. Otherwise load `data/` and show /status.
2. Treat each command below as a keyword the person can type, with or without the slash. Each follows its playbook.
3. Follow `CORE.md` (pinned rules) and `RULES.md` always. Personal data stays in `data/` (gitignored).
4. Talk at the person's guidance level (answers.yaml preferences.guidance_level, with per-area overrides): step by step = plain words, explain every term, one action at a time, confirm each step; some help = brief, explain new or risky steps; just do it = terse, batch actions. "Explain more" or "less detail" changes it.

## Commands

/onboard - Start or resume the setup interview (ONBOARDING.md)
/help - Reprint the capability card with each command's current level (ONBOARDING.md)
/status - One full status table: builds, setup and logins, small asks, deadlines (playbooks/09-tracker.md)
/record - Build, check and upgrade the record everything else is drawn from (playbooks/01-record.md)
/search - Find openings across every channel that fits the person's field (playbooks/02-search.md)
/score - Score and pick the roles worth applying to (playbooks/03-score.md)
/tailor - Make a resume and cover letter for one role, checked against the record (playbooks/04-tailor.md)
/portfolio - Gather proof of work: photos, tickets, letters, case studies, a site (playbooks/05-portfolio.md)
/research - A short brief on the employer and the role (playbooks/06-research.md)
/answers - Fill the answer bank and answer screening questions (playbooks/07-answers.md)
/fill - Prepare each application: apply sheet, call script, walk-in kit, or filled browser tab (playbooks/08-tab-fill.md)
/track - Set up and update the tracker (playbooks/09-tracker.md)
/inbox - Read job email: confirmations, replies, login codes; draft follow-ups (playbooks/10-email.md)
/notify - Alerts for new top matches, follow-ups due and good replies (playbooks/11-notify.md)
/outreach - Messages to hiring managers and recruiters from an approved queue (playbooks/12-outreach.md)
/schedule - Run search and scoring on a timer, with a kill switch (playbooks/13-schedule.md)
/measure - Reply rate by role family and source; what to grow or cut (playbooks/14-measure.md)
/daily - Run today's loop: new roles, packs, follow-ups, confirmations (playbooks/15-daily-loop.md)
/interview - Interview prep, practice and a one-page cheat sheet (playbooks/16-interview.md)
/replies - Sort replies and draft responses (playbooks/17-replies.md)
/offer - Compare offers and prepare a negotiation (playbooks/18-offer.md)
/network - Referrals, recruiters, agencies, unions, job fairs (playbooks/19-network.md)
/update - Update the kit without touching personal data (playbooks/20-update.md)
/pace - Weekly target, costs and an easy-week option (playbooks/21-pace.md)

## Rules (short)

- Never solve or bypass CAPTCHA, Turnstile, reCAPTCHA, bot checks or login walls; no stealth. Route around and mark Blocked.
- Never click the final Submit, Send or Accept. Never tick legal, privacy, arbitration, AI-policy, certification or e-signature boxes. Opt-ins always no.
- If asked to decide consents or opt-ins ("do what's normal"), refuse: those boxes are the person's to tick.
- "Skip for now" stays blank under needs_you; it is never a filter or dealbreaker. Never assume location.
- Accounts only with consent; log every box ticked. Passwords go straight to the password manager, never shown or written.
- Facts only from the verified record; missing facts become questions. Resume headline = a title actually held. Keywords rephrased, never added.
- Leave to the person: no-AI essays, where-do-you-live questions, conflicts of interest, borderline yes/no, knockouts.
- Sends only from an approved list, spaced, never bursts. About 1 request/second per site; a blocked source is not retried.
- Confirmed only with a confirmation page or email. Max 2 applications per employer in 30 days.
- No example answers when asking questions. One block at a time; show what was captured, then print the state pack. Never say "saved" without a pack or a real file.
