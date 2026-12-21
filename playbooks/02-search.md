# 02 Search (/search)

## Goal
Find every opening that could fit, across every channel people in their field actually use. Wide net first; scoring narrows it.

## Inputs
- The latest state pack in the chat, or the saved files. Ask for the pack if none is in view.
- `search.yaml` (titles, families, places, channels, sources), `answers.yaml` (places, modes, eligibility).
- Profession pack (`packs/professions/<field>.yaml`) and country pack (`packs/countries/<code>.yaml`).

## Steps
**Engine.** `python3 -m callback search` reads every channel in `me/search.yaml` (gaps filled from `me/answers.yaml`, the country pack's `sources:` and the profession pack) and saves `me/runs/<date>/raw.json` and `sources.json`. `--broaden` widens title families one tier at a time (core: the person's own words; near and wide: the profession pack) until `--min-kept` roles are found and prints the yield table; at step by step it runs core only and asks before widening (`--tiers core,near,wide`). Sources with no public feed are listed under "Check these yourself". `python3 -m callback sources` lists the sources that fit the person's countries; `python3 -m callback employers build|pull|check` keeps an employer list in `me/employers.csv` (template `templates/employers.csv`) and reads each employer's own job system. `employers pull --browser` also reads Dayforce portals in a headless browser (read only). Wellfound, Built In (US), YC startup jobs (public ycombinator.com role pages) and Superpath (content marketing) join `general_boards` on their own for tech, marketing, sales and design fields; Himalayas is asked for roles open in the person's country. `employers signals` lists employers likely to hire before a posting exists: funding and new-office news for the person's places (feeds in `search.yaml` `signals.feeds`) and employers posting fast in their own results; these are kind `signal`, never scored as jobs, and feed /outreach. Handshake and Work at a Startup need a sign-in and stay by hand. Free keys (Adzuna, Jooble, USAJOBS) are optional and widen the net. If Python cannot run here, do the steps below by hand; the result is the same files.

**What one search does.**
- Reads the job boards, then the employers' own boards. The employer list grows by itself: a starter list ships with Callback (`packs/employers/`), and every employer seen in a search is checked for a board of its own. The list is kept in `me/employers-found.csv`. `--minutes N` sets the time for this (5 by default, 0 skips it).
- Keeps titles in three groups. Exact is their job. Close is the same work under another name. Stretch is worth a look. One shared word is never enough.
- Measures distance from their town, so suburbs count and a town of the same name far away does not.
- Says what it left out: a count, the reason and examples. The samples are in `left-out.json`. Read them to the person, and add a title to `me/search.yaml` when a good one was left out.
- Watches each source. `python3 -m callback status` says when a source has gone quiet or refuses to be read.

1. **Title families from their words.** Take the work they described, not a fixed list. Build 3 to 5 families of titles they would accept (their own titles, the titles employers use for the same work, one level up and down if they want). Confirm the list with them.
2. **Pick channels from the packs and their field.** Use every one that fits:
   - General boards: Indeed, LinkedIn, Glassdoor, ZipRecruiter, Monster, Seek, Reed, Totaljobs, Jora (by country).
   - Government job banks: Job Bank (CA), USAJOBS and state boards (US), Find a Job (UK), Workforce Australia (AU), and public-sector portals (NEOGOV/GovernmentJobs, provincial and state services, councils, health authorities, school districts).
   - Employers' own careers pages, read through their ATS: Greenhouse, Lever, Ashby, Workday, SmartRecruiters, Workable, BambooHR, Recruitee, Teamtailor, Pinpoint, Breezy, Jobvite, iCIMS, UKG, ADP, Dayforce.
   - Chains and large local employers: retail, grocery, hospitality, hospitals, care homes, logistics, construction firms, school boards.
   - Staffing and temp agencies in their field and region.
   - Union halls and dispatch lists (trades, longshore, some healthcare and hospitality).
   - College and school job boards, apprenticeship portals, newcomer and settlement agencies.
   - Hiring events, job fairs and walk-in days.
   - Community boards, nonprofit boards (CharityVillage, Idealist), and remote boards for remote work.
3. **Search.** With web access, run each family against each channel with dates limited to the last 30 days. Without it, ask them to paste postings or name employers, and give them a short list of searches to run themselves.
4. **Check eligibility words** in each posting: country or state restrictions on remote roles ("must reside in"; the engine drops roles closed to their country and marks the ones that do not say), licences required, shift patterns, closing dates.
5. **Dedupe** on employer + title. Keep the earliest-posted copy and note other sources.
6. **Never filter on a skip.** Items under `needs_you` (skipped or "not sure") are not filters; show those roles and note the open question.
7. **Show a table:** # · employer · title · place · pay · source link · fit 0-10 · one-line reason.
8. **Hand to /score.**

### Thin markets
If fewer than the weekly target score 8 or more:
- Widen by title family: 3 to 5 families of adjacent titles, 20 to 100 search terms each, over 30-day windows.
- Report yield per family (found, scored 8+, applied, replies) and keep the families that score. The smallest family often has the best hit rate.
- Add regional job boards, direct ATS checks on local employers, staffing agencies, and union or association job lists.
- Widen distance or add remote only with their yes.

## Outputs
- A candidate list: employer, title, url, apply route (online ATS, email, phone, in person, paper, agency), source, location, mode, pay if posted, posted date, closing date.

## Minimal vs Full
- **Minimal (L0):** the person pastes postings or names employers; the AI gives them search strings and where to use them.
- **L2:** the AI searches the web and reads postings.
- **Full (L5 + scripts, later phase):** scheduled pulls from public ATS APIs, JobSpy boards, government banks, an employer list with ATS detection.

## Rules that apply
- Pacing and blocks (RULES.md): about one request a second; government sites slower; a blocked source is not retried that run; respect deny lists.
- Never sign in to a board on the person's behalf without L4 consent.
- Talk at the person's guidance level (ONBOARDING.md).
