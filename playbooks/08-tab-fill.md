# 08 Prepare and fill applications (/fill)

## Goal
Get each chosen application to the point where the person only has to check it and press Submit, by whatever route the employer uses: an online form, email, phone, walk-in, paper, or an agency.

## Inputs
- Shortlisted roles with tailored documents (/tailor), answers (/answers), research (/research).
- `answers.yaml`, tracker.

## Steps
**Engine.** `python3 -m callback fill kit <id>` writes the apply sheet and route kit to `me/packs/<id>/apply/` (works at every level). `python3 -m callback fill run [ids]` (L4) opens and fills browser tabs and prints the Just Submit / Needs you / Blocked table; `fill route` says how each role goes by its form system (tabs, the apply sheet in your own browser, your regular Chrome, the Job Bank stager, by hand) and why; `fill run` follows it. `fill status`, `fill refill`, `fill done <id>` and `fill accounts` manage the session. It refuses to run on a timer. If Python cannot run here, do the steps below by hand; the result is the same files.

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

### The tabs method (L4, the default for online forms)
One browser tab per role, filled by the agent and left on the final page. The person checks it and presses Submit. Use it for every ATS, Greenhouse and Ashby included. Engine: `callback/fill/tabs.py`, page scripts in `callback/fill/js/tabs.js`.
1. **Browser.** The dedicated profile (default port 9333), or the person's own job-search Chrome started with remote debugging (`--port 9222`). Callback opens a NEW page in the browser's default context only. It never touches pages in other contexts and never closes a tab it did not open; other agents may be filling tabs at the same time.
2. **Open and fill:** `fill tab <id>`. It fills from `me/answers.yaml` and the pack (`me/packs/<id>/`), uploads the files, then dumps every field to `_fill/dump-<id>.txt`.
3. **Fix by question text:** `fill set <id> '<JSON list>'` (or a file). Actions: `{"t":"text","label":"regex","value":"..."}` (or `"file":"essay.txt"`), `combo` (`match`, optional `search`), `select`, `radio`/`check` (`option`), `pill` (`choice`), `file` (`path`), `clear`, `skills` (`values` list, Workday). `fill opts <id> <label>` lists a dropdown's choices first; `fill text` and `fill file` do one field. Answers come only from `me/` and the pack; a question the record cannot answer goes to Needs you.
4. **Verify:** `fill dump <id>` after every round: `ok` filled, `--` empty, `*` required; it exits 3 while a required field is empty and updates the tab title and PROGRESS.md. Typed text in a dropdown's search box does not count, and password values are never shown. Status is Just Submit only when the dump shows every required field filled.
5. **Accounts:** only at the person's permission level (`accounts.consent`). `fill secret <id> <name>` types a stored password from their manager into the visible password fields without printing it. Creating the account is still a click the person may need to make.

6. **Live answers** (`callback/fill/live.py`, runs inside `fill tab`, `fill run` and `fill next`; `--no-live` skips it): after the answer bank, every field still empty is read from the live page (its real question, its options; dropdowns are opened to read them, then closed) and answered from `me/record.md`, `me/answers.yaml` and `me/facts.yaml` only, through the person's own AI (`CALLBACK_AI`: Claude Code, Codex or Gemini CLI run headless with no tools, or `CALLBACK_AI_CMD`). Choices must be the exact option text; "not in the record" stays blank. Never sent to the AI: consents, terms, attestations and signatures (the person's), conflict-of-interest and where-do-you-live questions, and essays on a page that asks for no AI. Self-ID uses `self_id` in answers.yaml, else the decline option. Essays go through the claims check; a failing answer gets one retry with the findings, then stays blank. Two rounds, so follow-up questions revealed by an answer are answered too. Answers are cached in `me/live-answers.jsonl`. With no headless AI, `fill live <id>` writes `_fill/live-<id>.json` (the questions and the prompt); the agent answers from the record and runs `fill live <id> --answers <file>`, which goes through the same checks.
7. **Crashed or closed tabs** (`callback/fill/recover.py`): "Page crashed" and "Target page, context or browser has been closed" are detected; the role is retried twice (`--retries`): on the same page when it is still there (only empty fields are filled), else the posting is reopened in a new tab. PROGRESS.md shows "Recovering: page crashed, attempt 2 of 3". At most 6 tabs stay open for the person (`--max-tabs`, `CALLBACK_MAX_TABS`); roles past the cap show as Waiting until some are submitted or closed.
8. **Workday page by page** (`callback/fill/workday.py`): Callback opens the posting's `/apply/applyManually` link, then reads which page it is on: Sign In / Create Account (email and stored password only with account consent; Create Account and Sign In are the person's clicks), My Information, My Experience (work history and education rows added from the record; rows the parser made are kept, empty boxes only), Application Questions, Voluntary Disclosures (the terms box is the person's), Self Identify, Review. It presses Save and Continue only through the guard and stops on a required empty field, a Workday error, or Review. It never presses Submit. After the person does their part, `fill next <id>` carries on in the same tab.

9. **Route by form system** (`callback/fill/systems.py`, `route` in quirks.json): Greenhouse, Ashby, Workday and unknown systems get a tab. Workable, ClearCompany, Paylocity, JazzHR and Rippling get the apply sheet for the person's own browser (Cloudflare Turnstile blocks automated Chrome at Submit). Lever, Indeed, LinkedIn and Wellfound: the person's regular Chrome with the apply sheet. Dayforce: by hand. Job Bank: `fill jobbank`. The URL decides first; when a page is read, a Turnstile widget or hCaptcha before the form moves it too. `fill tab` refuses a non-tab route unless `--force` (no check is ever bypassed either way).
10. **Job Bank** (`callback/fill/jobbank.py`): one tab, one posting at a time, 20 seconds or more (plus up to 8 of jitter) between page loads; a firewall page stops the run and Job Bank is not retried that day. "Show how to apply" is pressed (it only reveals text); an employer email becomes the role's apply route (`mailto:`) so `fill kit <id>` makes the email draft, which the person sends or approves. A Direct Apply posting is filled from the answer bank and left open; the share-my-email box and Submit are the person's. One Direct Apply per run.

Hard rules (enforced in `guard.py`): never Submit, Send, Apply or Accept; never solve or touch a CAPTCHA or bot check; never tick or answer "yes" to consent, terms, privacy, AI-policy, certification or e-signature questions (declining a marketing opt-in is fine); never type a signature. Navigation (`fill nav`, multi-step forms): never on a review or last step, never again once a review page has been seen in that tab, and never on Indeed or LinkedIn at all. On Indeed, Continue on an earlier page submitted an application once the review step had been reached. Swap a resume only through the file input. Before an Indeed submit, `fill indeed-check <id>`: Indeed reuses the last uploaded resume.

### ATS notes (from real forms)
The filler reads these as data from `callback/fill/quirks.json` (hosts, iframe, bot check, account, consent gate, unlabeled files, parser junk, multi-step, next buttons, signed-in session, closed signals). Add a new quirk there, not in code. Progress log: `me/runs/<date>/_fill/PROGRESS.md` (refill lost tabs with `fill refill`). Kits: `me/packs/<id>/apply/`. Every click and key press passes the guard in `callback/fill/guard.py`: final and legal buttons, terms boxes, submit-type buttons that are not Next or Continue, and Enter outside a dropdown are refused.
- **Paycor:** form in an iframe; the resume parser ticks "current employer" on every job, so check each one.
- **SmartRecruiters:** a page-2 "pick the answer that follows these instructions" question is a human check; it is the person's.
- **Airtable forms:** the drop zone refuses automated upload; the person attaches the file.
- **Greenhouse:** forms often sit inside an iframe (`?gh_jid=` pages); work inside the frame. Closed jobs redirect to the board with `?error=true`. New boards: searchable dropdowns, a phone Country dropdown already set to +1, a file-name chip replaces the file input after upload, reCAPTCHA at Submit. Self-ID race appears only after the Hispanic/Latino answer.
- **Lever:** often rejects automated browsers; give the apply sheet for the person's regular browser. hCaptcha may show at Submit.
- **Ashby:** button-style yes/no questions (`pill`); click the exact option. The resume upload autofills fields: upload first, wait, then dump.
- **Workday:** dropdowns are buttons (`combo` works on them); the skills box takes one skill at a time (`skills`); the parser adds junk work rows; there may be no cover letter slot. Pages and repeaters: step 8 above.
- **Jobvite / Talemetry:** a Privacy Agreement (I ACCEPT / I DECLINE) comes before the form; that is the person's.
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
