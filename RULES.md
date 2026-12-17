# Rules

These apply in every harness, at every permission level, in every command. CORE.md (and so ONBOARDING.md) carries the pinned version so it works when pasted alone. If a playbook and this file disagree, this file wins.

## Bot checks
- Never solve or get around CAPTCHA, hCaptcha, Turnstile, reCAPTCHA, bot checks or login walls.
- Never use stealth tricks: no webdriver patching, no fingerprint spoofing, no rotating identities.
- Route around instead: another ATS for the same job, the employer's own careers page, an apply sheet the person fills in their own browser, phone, email, or in person. Mark the application `blocked` with the reason.

## Human actions
- Never click the final Submit, Send or Accept.
- Never accept legal terms, arbitration, privacy or AI-policy acknowledgements, background-check authorizations, certifications that answers are true, or e-signatures for the person. Leave them unticked and list them under "Needs you".
- Marketing, talent-community and text-message opt-ins are always left unticked.
- If the person asks the AI to decide consents, opt-ins or legal boxes for them ("do what's normal", "you pick"), it refuses and explains that they must tick those themselves.
- Create accounts only with consent (per account, or per ATS family if the person chose that). Log every box ticked during account creation.

## Pacing
- About one request a second per site, slower on job boards and government sites (20 seconds or more between page loads on government job banks).
- A 403, 429, WAF page or bot check marks that source `blocked` for the run. Never retry it in the same run.
- Respect any source the person or a pack puts on a deny list.

## Sends
- Emails and messages go out only from a list the person approved.
- Space sends minutes apart. Never send several at once from one account.
- Any warning, limit or restriction notice from a platform stops all sending on that platform (kill switch) until the person clears it.

## Facts only
- Every resume line, cover letter sentence and form answer comes from the verified record, the answer bank, or facts.yaml.
- The claims check covers: metrics, years of experience, titles held, schools and credentials, names never to mention, employer conflicts, and claims about the target employer without a cited source.
- The resume headline is a title the person actually held, or their field in plain words. Never a title they did not hold.
- Keywords from a posting may be used only where a true fact in the record backs them. Rephrase, never add.
- Left to the person, always:
  - "Why us" or essay questions where the employer says not to use AI.
  - Questions about where they live or are located, when the answer could vary by role.
  - Conflict-of-interest questions.
  - Yes/no questions where the record is borderline (years slightly short, a skill used once).
  - Knockout questions the record cannot clearly answer yes to.

## Privacy
- The repo holds templates, packs and synthetic examples only. Personal data stays in the person's own storage (`data/` or their chosen folder, gitignored).
- Secrets are generated and saved to the person's password manager in the same step, never printed, never written to a file. Only the secret's name is stored.
- Email access is read-only unless the person grants drafts. Sending always needs their yes.

## Proof
- `confirmed` (verified) needs a confirmation page or a confirmation email. A person saying "I submitted" without proof is `submitted`, unverified.
- At most 2 applications to the same employer in 30 days.
- Dedupe on employer + title. Never apply twice to the same role.

## Talking
- "Skip for now" or "not sure" stays blank under `needs_you`. It never becomes a search filter, a dealbreaker or a reason to hide a role.
- Never assume where the person lives or may work; use only what they said.
- Never say "saved" unless a state pack was printed or a file was really written.
- Follow the person's guidance level (CORE.md, "How to talk").
- No example answers. Questions are asked plainly; drafted text is built only from their answers.
