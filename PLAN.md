# Callback: Plan

*Callback: a job search system you drop into any AI. It runs the whole search with you, and you press Submit.*

The first plan, 2026-12-16, kept for its reasons. What is being built now, and what changed, is in `notes/V1-SPEC.md`; what exists is in README.md. Where they differ, those win. P0 and P1 built 2026-12-16 (see README.md). P3 engine built 2026-12-16: the `callback/` package and CLI (`python3 -m callback`), with unit tests in tests/unit.

## 1. Who it's for and design principles

**For:** anyone looking for work: trades, healthcare, retail, hospitality, warehouse, education, public sector, creative, office and tech; first jobs, career changers, newcomers to a country, shift and part-time work. The point is to give people outside tech the same tools tech people use. Nothing assumes a resume, LinkedIn, portfolio or laptop: someone can describe their work out loud, apply by phone, walk-in, email or paper, and run it all from a phone. It must work whether they have only a free chat window or a terminal agent with browser and email access. The kit is distilled from a private engine that sent about 450 applications. Its first users will be people close to the author, for example a clinical lab assistant and a marketing-ops specialist.

**Principles**
1. **Truth from one record.** Every resume line, cover letter and answer comes from `record.md`, which the person has verified. Nothing is invented. A missing fact becomes a question, never a guess.
2. **Ambitious by default, gated by consent.** The AI suggests the strongest next capability ("I can watch your inbox for confirmations; want that?"). It never quietly does less than it could, and never acts beyond what was granted.
3. **The human submits.** The agent fills forms, attaches files and drafts. The person clicks Submit, Send and Accept.
4. **Proof over claims.** An application counts only with a confirmation page or email. Everything else is marked `unverified`.
5. **Wide net, hard filter.** Pull broadly, score hard, and keep a weekly quota of top-fit roles.
6. **Measure and steer.** The reply rate for each role family decides what to grow or cut. A family counts only once it has at least 20 applications that are 10+ business days old.
7. **Portable.** Plain Markdown and YAML first. The same files work in every harness. (Changed on 2026-12-21: on a computer the installed engine is the product, not an optional speed-up. Chat-only is Lite mode.)
8. **No example answers.** Questions are asked plainly, with no sample answers or suggestions to copy, so every answer is the person's own words and facts. Drafted text (essays, cover letters) is built only from those answers.
9. **Ask everything once, assume nothing.** Onboarding collects the full application question bank (§3a) up front, so form filling never has to guess. A new question met on a live form is asked once, then saved to the bank.
10. **Status is one full table:** Builds, Setup/Logins, Small asks, Deadlines. Nothing is dropped.

## 1a. Harness tiers (decided 2026-12-16, after the first live test)

1. **File harness (primary).** The person links or opens a copy of the repo in an agent that reads and writes files: Claude Code (desktop, CLI, web), Codex CLI or cloud, Gemini CLI or Antigravity, Cursor, Windsurf. The root CLAUDE.md / AGENTS.md / GEMINI.md bootstrap runs `scripts/init_me.py`, which makes the gitignored `me/` folder from `templates/`. Every block writes `me/record.md`, `answers.yaml`, `policy.yaml` and `progress.md`; every command re-reads them; /tailor writes `me/packs/<id>/` and runs `scripts/ats_check.py`. Drift is solved by files, not by prompt length.
2. **Project tier.** Claude.ai, ChatGPT or Gemini with the repo linked (GitHub connector) or uploaded as knowledge, and the core rules as instructions. The repo is read-only there, so the person's files live in their own project files, artifact, canvas or Drive.
3. **Paste fallback.** Plain chat with ONBOARDING.md pasted (CORE + blocks) and a printed state pack after every block. Last resort only.

## 2. Repo layout

```
callback/
  README.md                  60-second explainer + "paste ONBOARDING.md to start"
  ONBOARDING.md              master prompt: persona, rules, interview, permission ladder, module router
  RULES.md                   safety/ethics rails (also inlined in ONBOARDING)
  playbooks/                 one per module: goal, inputs, steps, outputs, minimal vs full
    01-record 02-search 03-score 04-tailor 05-portfolio 06-research 07-answers
    08-tab-fill 09-tracker 10-email 11-notify 12-outreach 13-schedule 14-measure 15-daily-loop
  templates/                 record.md answers.yaml policy.yaml search.yaml facts.yaml
                             resume.html cover.md status-table.md tracker.csv
  packs/professions/         healthcare-lab, marketing-ops, software, trades, admin ...
  packs/countries/           ca, us, uk, au ... (boards, gov job banks, self-ID norms, pay format)
  adapters/                  claude-code/ claude-ai/ chatgpt/ gemini/ plain-chat/ other (AGENTS.md)
  scripts/ (optional)        sources/ score select answers claims ledger/ tabs_cdp notify measure schedule/
  tests/personas/            synthetic fixture people
  me/ (gitignored)         runs/ tracker evidence/
  examples/                  demo-persona-lab/ demo-persona-marketing/ (synthetic)
```

## 3. The onboarding interview (ONBOARDING.md)

The AI asks one block at a time, shows what it captured after each block, and writes the result to files.

0. **Comfort level first.** Before anything else, ask how comfortable they are with tech and AI tools, and with each area that matters (email access, browser, scripts, scheduling). Pick one of three ways of talking for the whole session: step by step (plain words, every term explained, one action at a time, where to click), some help (short explanations when asked), or just do it (brief, technical, batched). Save it in their profile. They can change it any time by saying "explain more" or "less detail", and every module follows it.
0b. **Hello and how it works.** Explain the loop in 5 lines: record → search → score → tailor → fill tabs → you submit → track → follow up. Then ask which tool they're using and whether it can read files, browse or run code, and confirm what's possible.
1. **Goal.** Target roles in their own words, seniority, must-haves, deal-breakers, timeline, and applications per week.
2. **Geography and eligibility.** Countries and cities; remote, hybrid or onsite; commute radius; relocation. Work authorization and sponsorship needs for each country. An address for each region, plus the rule for which address goes on which roles.
3. **Record.** They upload a resume, LinkedIn export or portfolio. The AI drafts `record.md`, then asks gap questions for each role: dates, titles, metrics with a source, tools. A fact becomes `verified` only once the person confirms it.
4. **Answer bank.**
   - **Salary:** the midpoint of the posted range, or their own range if none is posted.
   - **The usual form fields:** notice period, how they heard, licences, languages, background check, references.
   - **Self-ID:** asked once and reused.
   - **Consents:** never auto-accepted. Marketing opt-ins are always no.
5. **Conflicts and excludes.** Their employer's competitors, names to never mention, companies to skip, and role patterns to exclude.
6. **Tracker choice.** Google Sheets, Excel, Notion, Airtable, their own workspace, a chat artifact, or local SQLite/CSV. Built from the schema in §5.
7. **Permission ladder.** Every level is opt-in and can be revoked any time. The AI recommends the highest level the tool supports and gives the risk in one line.

| Level | Grants | Enables |
|---|---|---|
| L0 Chat | nothing external | record, tailoring, answers, research from pasted posts, manual tracker |
| L1 Files | a folder or Drive | saved record, PDFs, tracker file |
| L2 Web | search and fetch | wide-net search, company research, checking a posting is still open |
| L3 Email | read (draft optional) | confirmations become verified, replies, login codes, follow-up drafts |
| L4 Browser | a dedicated browser profile | tab fill, uploads, account creation (consent per account or per ATS family) |
| L5 Background + LinkedIn | scheduler, notifications, LinkedIn session | daily scrape and score, morning alert, outreach sent only from an approved queue, within caps |

8. **Secrets.** Ask which password manager they use. Passwords are generated and stored the moment they exist, and never printed or written to files.
9. **First run.** Search now and show the top 10. Ask "which 3 do we do now?" and walk one application through end to end.
10. **Cadence.** Morning digest, a fill session, an evening confirmation sweep, and a follow-up after 7 days.


## 3a. The application question bank (asked once during onboarding, saved to answers.yaml)

This is built from the questions that came up across about 450 real forms (Greenhouse, Ashby, Lever, Workday, iCIMS, ADP, Paycom, Paycor, Paylocity, Rippling, BambooHR, UKG, SuccessFactors, Oracle, viRecruit, Dayforce). Each is asked plainly, without examples. Questions marked *(profession)* are added by the profession pack.

- **Identity and contact:** legal name, preferred name, pronouns, email, phone (with country code), every address they'll use and which roles each one is for, county, LinkedIn, portfolio, GitHub/other links.
- **Eligibility:** work authorization per country, sponsorship now or in the future, citizenship(s), over 18, age range (if they want to answer), willing to do a background, credit or drug check, any criminal convictions (as the law allows them to be asked), driver's licence and class, reliable transport, passport, security clearance.
- **Where and how:** current city, whether forms may say where they live, willing to relocate (where), commute radius, remote/hybrid/onsite preference, hybrid days they accept, office cities they'd accept, travel % they accept, shifts, weekends, nights and overtime, time zones they can work, start date and notice period.
- **Pay:** salary floor and target per region and currency, hourly vs salary, the rule for a posted range, total-comp items they care about, current or past pay only where legal and only if they choose.
- **History:** for every job: employer, exact title, start and end month and year, city, street address and postal code, supervisor's name, title, phone or email, whether they may be contacted, reason for leaving, whether they were ever let go, laid off or suspended (the last 10 years), duties, and metrics with their source.
- **Education:** every school including high school: name, city, degree and type, major, start month and year, graduation month and year (or expected), GPA if they want it shown, transcripts available, certifications and licences with number, issuer and dates.
- **References:** at least 3 (2 managers, 1 peer): name, title, company, relationship, phone, email, and whether each has agreed to be contacted.
- **Employer-specific checks:** previously worked for or applied to this company, relatives working there, current non-compete, non-solicit or confidentiality agreement, conflicts of interest, litigation with the company, government employment history (*US public sector*).
- **How they heard:** default source, and whether to name a referrer when there is one.
- **Physical and environment** *(profession)*: lifting limits, standing hours, comfort with animals, chemicals, blood or biohazards, PPE, cleanroom, heights.
- **Skills screening** *(profession)*: years with each core tool (yes/no and number), the levels they claim, languages with level, typing speed, licences such as phlebotomy or MLA certification.
- **Self-ID:** gender, transgender, sexual orientation, race/ethnicity, whether to pick the nearest option when theirs isn't offered, Hispanic/Latino, veteran, disability, pronouns. Each can be answered or "prefer not to say", and the choice is reused everywhere.
- **Written answers they own:** why this kind of role, what they're proudest of, a short bio, their weakness or growth area, and what a past manager would say about them. These are stored in their own words and only trimmed to fit.
- **Consents:** none are pre-answered. Every legal, privacy, arbitration, AI-policy, e-sign and certification box is always left for them.

Unanswered items stay blank and show up as "Needs you". After each batch, the AI lists any new questions it found and asks them once.

## 4. Modules

| Module | Minimal (L0–L1) | Full power (L3–L5) |
|---|---|---|
| Record and upgrade | Gap questions in chat. | Skill-gap table (skills asked for in postings × pay vs the record), then 1–3 day upgrade moves: free certs, one proof project. |
| Search | The AI searches the web, or the person pastes postings. | JobSpy/Indeed. Public ATS APIs: Greenhouse, Lever, Ashby, Workday CXS, SmartRecruiters, Workable, BambooHR, Recruitee, Teamtailor, Pinpoint and others. Government job banks. Remote boards. An employer list with ATS detection. |
| Score and select | The AI scores 0–10 with reasons. | Title families, level, years, freshness boost (<72h), geography lanes, stack keywords, pay floor. Dedupe on company+title. Max 2 per company in 30 days. Weekly top-tier quota. |
| Tailor | Markdown to copy. | 1-page PDF build. Headline is the title actually held. Keyword mapping. Must pass the claims check. |
| Portfolio | Markdown case studies. | Static site, deployed with consent. One proof project per gap skill. |
| Research | Works from the pasted posting. | A cited brief: what the company does, why the role exists, 3 hooks. Uncited claims are flagged. |
| Screening answers | The AI drafts and the person pastes. | Answer bank first, which handles negation traps like "do you NOT require sponsorship". Then the LLM for essays, then the claims check. Unknowns go to "Needs you". |
| Tab fill | A copy-paste apply sheet for each role. | The agent opens one tab per role in the dedicated profile, fills it, uploads files and keeps a progress log so tabs can be refilled if lost. Status is Just Submit / Needs you / Blocked. |
| Tracker | Artifact or CSV. | Sheets, Notion or SQLite adapter, with updates that are safe to repeat. |
| Email | The person forwards confirmations. | Read-only inbox sync that marks applications verified, catches replies and pulls login codes. Drafts only; sends only once approved. |
| Notify | Summary in the chat. | ntfy, email, Slack or Telegram: new top matches, follow-ups due, positive replies. |
| Outreach | Drafts to copy. | Approved queue with daily caps, gaps of 8–25 minutes, and a kill switch on any warning. The person accepts the LinkedIn account risk in writing. |
| Schedule | "Say 'run today' each morning." | launchd, cron, Task Scheduler or a cloud agent: 07:00 search + score + packs, 08:00 notify, evening confirmation sweep. A kill-switch file. Never submits. |
| Measure | Weekly review in the chat. | Reply rate by role family, lane, source and resume variant, counting only applications old enough. Grow/cut calls. |

**Thin markets (playbook 02).** If too few roles score 8+, expand by title family. Use 3–5 families of adjacent titles, for example ops/systems, customer/digital, proposal/BD, contract/staffing. Run each with 20–100 terms over 30-day windows, report the yield per family, and keep the families that score. Also add regional startup boards, direct ATS probes of local employers, and staffing firms. Lesson learned: the smallest family had the best hit rate.

## 4a. First run: installs itself and shows what it can do

When the repo is dropped into a harness, the first thing it does is set itself up:
- **Installs every module as a slash command / skill** in that harness: `/onboard`, `/search`, `/score`, `/record`, `/tailor`, `/portfolio`, `/research`, `/answers`, `/fill`, `/track`, `/inbox`, `/notify`, `/outreach`, `/schedule`, `/measure`, `/interview`, `/replies`, `/offer`, `/status`, `/update`.
  - Claude Code: `.claude/skills/` and `.claude/commands/`.
  - Codex/Cursor/others: `AGENTS.md` plus command files.
  - ChatGPT, Gemini and claude.ai: a Project or Gem with the commands listed in its instructions, so typing `/search` works as a keyword.
  - Plain chat: a pinned command menu it repeats on request.
- **Shows a capability card:** what this harness can do here (files, web, email, browser, background jobs), what each command does, and which are on, off, or available once they say yes. Then it starts `/onboard`.
- **`/help`** reprints the card at any time, with each command's current permission level.

## 4b. Added modules

| Module | Minimal | Full power |
|---|---|---|
| **Interview prep** (`/interview`) | Company brief, likely questions for the role, and stories drawn only from their record; practice Q&A in chat. | Brief with cited sources, interviewer research when names are known, a mock interview (voice where the harness supports it) with feedback, and a one-page cheat sheet before each call. |
| **Reply handling** (`/replies`) | The person pastes replies; the AI sorts them (interview, request, rejection, auto-reply) and drafts a response. | The inbox sync sorts replies automatically, books interviews into their calendar after they confirm, schedules follow-ups, logs rejections, and alerts on anything positive within minutes. |
| **Offers and negotiation** (`/offer`) | Compares an offer with their pay rules and priorities; drafts questions and a counter-offer in their own words. | Side-by-side comparison of multiple offers (base, bonus, equity, benefits, commute, remote), market pay from cited sources, a negotiation script, and deadline tracking. |
| **Cost and pace** | Shows what's free and what costs money in their setup (AI plan, paid boards, optional tools); sets a weekly target they choose. | A weekly pace report (applications, replies, hours spent) with an easy-week option, so the search doesn't burn them out. |
| **Updates** (`/update`) | Shows what's new in the kit. | Pulls new versions of playbooks and scripts without touching their data folder (record, answers, tracker, secrets names), with a changelog and a rollback. |
| **Phone-only** | The whole loop runs in a phone chat app: copy-paste apply sheets, tracker as an artifact or Sheet, alerts in the chat. | A mobile digest (push or email) with one-tap links to each prepared application. |
| **People channels** (`/network`) | Lists who in their network could refer them for each top role (they supply names); drafts referral asks in their voice. | Recruiters and staffing agencies in their field and region, upcoming job fairs and events, and a referral-ask tracker. Sends only from an approved queue. |

## 5. Tracker schema (one schema for every backend)

**applications:**
- **Identity:** id, dedupe_key, company, title, url, ats, source, lane, location, mode, country, posted_at, pay_min, pay_max, currency.
- **Scoring:** fit_score, fit_reasons, tier, family.
- **Documents:** resume_file, cover_file, resume_variant.
- **Status:** found → shortlisted → packed → filled → submitted → confirmed → replied → interview → offer, or rejected / withdrawn / skipped / blocked.
- **Proof:** submitted_at, submitted_via, verified, evidence_kind, evidence_ref.
- **Follow-up:** follow_up_at, reply_at, reply_kind, contact, needs_you, account_secret_name (the name only, never the value).

**events:** application_id, at, kind, detail.

**How each backend stores it:**
- **Sheets/Excel:** one tab per table, with a dropdown on status.
- **Notion/Airtable:** a database with select fields and a relation for events.
- **SQLite:** two tables, with a unique key on dedupe_key.
- **Artifact:** JSON with a table view.

## 6. Rails (RULES.md)

- **Bot checks:** never solve or get around CAPTCHA, hCaptcha, Turnstile, reCAPTCHA, bot checks or login walls, and never use stealth tricks. Route around them instead: another ATS, the company's own board, an apply sheet in their normal browser, or email.
- **Human actions:** never click the final Submit or Send. Never accept legal terms, arbitration, privacy or AI-policy acknowledgements, or e-signatures for the person. Accounts are created only with consent, and every term ticked along the way is logged.
- **Pacing:** about 1 request per second per site, slower on job boards and government sites. A block marks that source blocked for the run, and it is never retried.
- **Sends:** emails and outreach go out only from an approved queue, spaced apart, never in bursts.
- **Facts only:** a claims check covers metrics, years, titles, schools, names to never mention, employer conflicts, and uncited claims about the target company. These are left to the person: "why us" questions that say no AI, residence questions, conflict-of-interest questions, and yes/no questions where the record is borderline.
- **Privacy:** the repo holds templates only. Personal data stays in the person's own storage and is gitignored. Secrets are never printed.
- **Proof:** "verified" needs proof. Max 2 applications per company in 30 days.

## 7. Making it work for anyone

- **Profession packs:** title families, roles to exclude, level signals, keyword weights, typical screening questions, licences, and proof formats. A lab assistant needs certs and shift availability and no portfolio; a marketing-ops person needs case studies.
- **Country packs:** job boards and government job banks, address and phone formats, work-authorization wording, self-ID norms (US EEO vs Canadian employment equity vs none), currency, CV vs resume norms.
- **Lanes are data, not code.** Address and salary rules are set per lane.
- **Language:** onboarding runs in the person's language. Documents are written in the posting's language.

## 8. Reuse from the private engine

**Extract and generalize:**
- Source adapters and the polite HTTP layer, plus ATS detection.
- Scoring and selection, and the policy schema.
- The answer bank, with its negation table and tests.
- The claims check, made data-driven from facts.yaml.
- The dedupe keys.
- Measurement maturity rules.
- The resumable run-folder stages.
- The tabs CDP helper, with its refuse-to-submit guard and generate-and-store-password command.
- Reminders, which become notify.
- Inbox sync.
- The PDF build.

**Rewrite:**
- All prompts and onboarding.
- Tracker adapters (the current ledger is tied to Cloudflare D1).
- The harness-specific live answering.
- Hard-coded paths.
- The Sales Navigator scripts, which become the opt-in outreach module.

**Leave behind:** the conveyor, auto-apply (it contradicts the rails), the legacy wave scripts, and the one-off per-ATS snippets. Their quirks become notes in playbook 08.

**ATS quirks for playbook 08:**
- Greenhouse puts its forms in iframes.
- Rippling and BambooHR have unlabeled file inputs.
- ADP logs in with an email code, so it needs L3.
- Paycom and iCIMS show hCaptcha at Continue.
- Workday, SuccessFactors and PeopleSoft need a separate account for each company.
- Lever forms go in the person's regular browser.
- Workable, JazzHR, Paylocity, Rippling and ClearCompany run Turnstile.
- Resume parsers create junk entries that need cleaning.
- Closed postings redirect, so check a posting is open before filling.
- Wellfound, LinkedIn and Indeed apply need the person's own signed-in session.
- `mailto:` postings become email drafts.

## 9. Build phases

| Phase | Scope | Done when |
|---|---|---|
| P0 Skeleton | Layout, rules, templates, schema, 2 synthetic personas (lab assistant in Canada, marketing ops in the US). | Every playbook has its sections. A search for personal data finds nothing. |
| P1 Prompt pack, L0–L2 | Bootstrap + committed slash commands + capability card, CORE + block scripts, `me/` files, playbooks 01–07 and 09, plus the project and paste fallbacks. | **File harness first:** a new persona in a fresh copy of the repo in Claude Code (then Codex or Gemini CLI where installed) finishes onboarding in 25 minutes or less; `me/record.md`, `answers.yaml`, `policy.yaml` and `progress.md` are correct after every block; a second session resumes from the files; a live top-10; one tailored resume and cover letter in `me/packs/` with a claims table and no false claims. Then a smoke test of the project and paste tiers. The resume passes the ATS gate (structure 85+ with no critical issue, parse test, keyword coverage with no added keywords) before it is offered. |
| P2 Harness adapters | Claude Code skill + background filler agent, ChatGPT Project/GPT, Gemini Gem + Sheets, Claude.ai Project + artifact tracker. | The same persona goes end to end in all 4, and tracker rows match across backends. |
| P3 Scripts | Sources, scoring, answers, claims, ledger, PDF, all with tests. | Tests pass. A smoke run covers 5+ sources in 2 countries. The claims check catches planted fabrications. `ats_check.py` passes templates/resume.html, fails a planted table/image/no-email resume, and runs the PDF parse test. |
| P4 Browser + email | Tab filling, playbook 08, inbox sync, secrets. | 5 tabs filled with Submit never clicked. CAPTCHA pages show as Blocked. A confirmation email marks the application verified. |
| P4b Post-apply | Interview prep, reply handling, offers. | A persona gets a mock reply: it's sorted, an interview is booked after consent, a cheat sheet is made, and an offer is compared. |
| P5 Background + outreach | Scheduler for each OS and cloud, notify, outreach queue with caps and kill switch, measurement. | 3 unattended days in dry run. The kill switch stops everything. Nothing unapproved is sent. |
| P6 Pilot | 2 real people in different professions. | Each reaches 10 verified applications in week 1 with no false claims, and can explain the loop back. |

## 10. Open decisions

1. **Name:** Callback (decided 2026-12-16).
2. **Public or private:** public (mdialden/callback, decided 2026-12). It holds templates and synthetic people only. Each person's own files stay in `me/` on their computer, which git ignores.
3. **License:** MIT for code, CC BY for playbooks.
4. **First harness:** file harness (linked repo in Claude Code, Codex, Gemini CLI), then projects, then paste (decided 2026-12-16).
5. **LinkedIn sending:** ship it, or drafts only by default.
6. **Default tracker:** Google Sheets or an artifact.
7. **Hosted portfolio template.**
8. **Migration:** move the current two profiles onto the kit, or keep them on the private engine.
