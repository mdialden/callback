# 08 Prepare and fill applications (/fill)

## Goal
Get each chosen application to the point where the person only has to check it and press Submit, by whatever route the employer uses: an online form, email, phone, walk-in, paper, or an agency.

## Inputs
- Shortlisted roles with tailored documents (/tailor), answers (/answers), research (/research).
- `answers.yaml`, tracker.

## Steps
**Engine.** `python3 -m callback fill kit <id>` writes the apply sheet and route kit to `me/packs/<id>/apply/` (works at every level). `python3 -m callback fill run [ids]` (L4) opens and fills browser tabs and prints the Just Submit / Needs you / Blocked table; `fill status`, `fill refill`, `fill done <id>` and `fill accounts` manage the session. It refuses to run on a timer. If Python cannot run here, do the steps below by hand; the result is the same files.

1. **Check the posting is still open** before any work. Closed postings often redirect to the job board or show an error page; mark them `skipped: closed`.
2. **Pick the route** from the posting:
   - **Online ATS form:** see "Online forms" below.
   - **Email a resume:** draft the email (subject with title and reference number, short body from the cover letter, both files attached). The person sends it.
   - **Phone:** a call script: who to ask for, a 20-second intro from the record, two questions to ask, what to say if asked to come in, availability ready to read out.
   - **Walk-in or hiring event:** a printable resume, a list of what to bring (ID, tickets and certificates, references, work permit, availability written down, pen), what to wear for the field, the 20-second intro, and the best time to go if known.
   - **Paper form:** an apply sheet with every answer laid out in the form's order so they can copy it by hand.
   - **Agency or union:** registration checklist and documents.
3. **Apply sheet for every role,** whatever the route: role, link, documents, every answer in form order, "Needs you" items at the top, consents they must tick themselves.
4. **Update the tracker** with route, status (`filled` or `packed`) and needs-you items.

### Online forms
- **L0 to L3:** the apply sheet; the person fills it in their own browser.
- **L4:** the agent opens one tab per role in the dedicated browser profile, fills it from the apply sheet, attaches files, and keeps a progress log (`_fill/PROGRESS.md`) so lost tabs can be refilled. Each tab ends in one state:
  - **Just Submit:** everything filled; consents listed for them.
  - **Needs you:** specific questions only they can answer, listed per tab.
  - **Blocked:** a bot check, login wall, or consent gate before the form; the reason and the next step.
- After filling, read every field back and fix anything the page changed (parsers and auto-complete often rewrite fields).

### ATS notes (from real forms)
The filler reads these as data from `callback/fill/quirks.json` (hosts, iframe, bot check, account, consent gate, unlabeled files, parser junk, multi-step, next buttons, signed-in session, closed signals). Add a new quirk there, not in code. Progress log: `me/runs/<date>/_fill/PROGRESS.md` (refill lost tabs with `fill refill`). Kits: `me/packs/<id>/apply/`. Every click and key press passes the guard in `callback/fill/guard.py`: final and legal buttons, terms boxes, submit-type buttons that are not Next or Continue, and Enter outside a dropdown are refused.
- **Paycor:** form in an iframe; the resume parser ticks "current employer" on every job, so check each one.
- **SmartRecruiters:** a page-2 "pick the answer that follows these instructions" question is a human check; it is the person's.
- **Airtable forms:** the drop zone refuses automated upload; the person attaches the file.
- **Greenhouse:** forms often sit inside an iframe (`?gh_jid=` pages); work inside the frame. Closed jobs redirect to the board with `?error=true`.
- **Lever:** often rejects automated browsers; give the apply sheet for the person's regular browser. hCaptcha may show at Submit.
- **Ashby:** button-style yes/no questions; click the exact option.
- **Workday, SuccessFactors, PeopleSoft, Taleo, Oracle:** a separate account per employer. Create one only with consent, store the password in the manager in the same step, log any terms ticked.
- **iCIMS, Paycom:** hCaptcha after the email step or at "Continue"; mark Blocked and hand over.
- **Workable, JazzHR, Paylocity, Rippling, ClearCompany:** Cloudflare Turnstile at Submit; the person submits in their own browser if it fails.
- **BambooHR:** dynamic field ids; match by label. reCAPTCHA checkbox at Submit.
- **Rippling, BambooHR, Airtable forms:** file inputs may be unlabeled or refuse automated upload; find the input by type, or hand over the attachment.
- **ADP:** logs in with an emailed one-time code (needs L3); drafts restore, but typed answers may not have saved, so re-check every text box.
- **Paylocity, Paycor, Dayforce:** ask for each past employer's street address, postal code, supervisor and reason for leaving; these come from the answer bank (5e).
- **Breezy, Paylocity, Dayforce, discovered.ai:** the resume parser creates junk or misdated entries; delete or fix them before handing over.
- **UKG, ADP, Oracle:** a privacy-consent gate before the form; that is the person's click (Blocked: consent gate).
- **Indeed, LinkedIn Easy Apply, Wellfound:** need the person's own signed-in session.
- **Government banks:** slow page loads (20 s+ between pages); stop at a firewall page.
- **`mailto:` postings:** become email drafts.
- **Remote roles with location lists** ("must reside in one of these states", "Remote within Poland"): check eligibility before filling; leave the residence question for the person.
- **Knockout questions** the record cannot clearly support: stop and ask; do not fill the rest until answered.
- **Video or recorded answers, handwritten or "no AI" essays:** list for the person; never generate.

## Outputs
- Per role: apply sheet, and depending on route an email draft, call script, walk-in kit, or a filled tab.
- Status table: role, route, state (Just Submit / Needs you / Blocked), the exact asks.
- Tracker rows updated.

## Minimal vs Full
- **Minimal (L0 to L3):** apply sheets, scripts and kits; the person fills and submits.
- **Full (L4):** filled tabs in a dedicated profile, progress log, refills, account creation with consent.

## Rules that apply
- Bot checks, human actions and secrets (RULES.md): never click Submit, never tick consents, never solve a CAPTCHA.
- Pacing: one form at a time per site.
- Talk at the person's guidance level (ONBOARDING.md); at "guide me step by step", walk them through submitting each tab.
