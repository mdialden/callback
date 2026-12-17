# Integration: sources (callback/sources/**, callback/http.py)

Every old entry point still works: `run_all(cfg, http, pasted_dir=, max_terms=, only=, progress=)`,
`jobspy_boards.available/SITES`, `boards.fetch_board/BOARDS/BOARD_COUNTRY/NeedsKey`, `ats.board/FAMILIES/parse_*`,
`detect.detect/detect_in_text`, `base.make_row/norm_country/strip_html`, `Http(...)`.
Tests: tests/unit/test_sources_*.py (offline, fixtures in tests/unit/fixtures/sources, helper tests/unit/_fakehttp.py).

## What is there now

- 20 ATS families read automatically: Greenhouse, Lever, Ashby, Workable, SmartRecruiters, Recruitee, Teamtailor,
  BambooHR, Workday CXS, Pinpoint, Breezy, Personio, iCIMS Attract (jibe), UKG/UltiPro, ADP WFN, Jobvite, iCIMS,
  NEOGOV/GovernmentJobs, HRsmart, JazzHR. Detected but by hand only (no public feed): Taleo, SuccessFactors,
  Oracle, Dayforce, PeopleSoft, Paycom, Paylocity.
- Boards: indeed linkedin glassdoor ziprecruiter google bayt naukri (python-jobspy, optional), adzuna and jooble
  (free keys), usajobs (free key), jobbank, findajob, nhsjobs, charityvillage, remotive, remoteok,
  weworkremotely, himalayas, jobicy, arbeitnow.
- Any other page: `pages.py` reads schema.org JobPosting data, a linked job RSS feed, or posting-like links. This
  covers local employers, staffing agencies, union dispatch boards and city portals.
- `universe.py`: employer CSV -> detect ATS (URL, page, one link hop) -> slug probe on 8 public APIs (board name
  must match the company) -> pull. `validate()` marks dead boards `stale-<ats>`.
- `families.py`: title families from the person's own words + profession pack, tiers core/near/wide, `broaden()`
  widens only while the yield is under `min_kept`, and `yield_table()` reports roles kept per family.
- `catalog.py`: which sources fit which country, public-sector portals we can read, and a by-hand link list
  (portals, apprenticeship, unions, agencies, newcomer services) for US, CA, GB, AU plus global agencies.
- `http.py`: jitter, busy-board pacing (3 s), GET cache (memory; disk with `cache_dir`), blocked-host memory across
  runs (`blocked_file`, `blocked_days`), `host_intervals`, `stats()`, `for_person(me_dir)`. POSTs are no longer
  cached unless the caller passes `use_cache=True` (the track area asked for this).
- Report statuses gain `by hand` (note holds the link). Rows gain optional `family`, `family_tier`, `lane`,
  `closes_at`, `employment_type`, `union`, `kind` = job | dispatch | agency.

## cli.py changes to make

1. `cmd_search`: build the client with the person's memory, and print the yield table when families have tiers.
   ```python
   http = H.for_person(paths.me_dir(), max_requests=a.max_requests)
   if a.broaden:
       from .sources import families as F
       rows, info = F.broaden(cfg, lambda c: run_all(c, http, pasted_dir=paths.me("pasted"), max_terms=a.terms,
                                                     only=..., progress=say),
                              min_kept=a.min_kept, tiers=("core",) if guided else F.TIERS)
       report = {k: v for rep in info["reports"].values() for k, v in rep.items()}
       (d / "families.json").write_text(json.dumps(info["yields"], indent=1)); out(F.yield_table(info))
   ```
   `guided` = `preferences.guidance_level` is the most hands-on level: run core only, show the table, and ask before
   widening (`--tiers near,wide` on the next run). Other levels widen automatically.
   New flags: `--broaden`, `--min-kept N` (default 15), `--tiers core,near,wide`, `--workers N` (default 4),
   `--details N` (descriptions fetched per source, default 10; 0 for speed).
   Print `by hand` rows under their own heading ("Check these yourself") instead of in the main table.
2. `search_config`: when no channels are chosen, replace the hard-coded default with
   ```python
   from .sources import catalog, families as F
   ch = catalog.channels_for(countries, modes, regions=regions,
                             fields=catalog.fields_for_packs(prof.answers.get("packs") or []),
                             country_packs={cc: load_country_pack(cc) for cc in countries})
   ```
   and when `families` is empty build them with
   `F.families_from_words(goal.target_work, F.load_pack(pack_id))` (keeps the person's words first; replaces the
   inline splitter there). If `me/employers.csv` exists, set `cfg["employers_csv"]` to it.
3. New subcommand `employers` (universe):
   - `employers build [--csv me/employers.csv] [--no-probe] [--redetect]`: `universe.load_csv` -> `universe.build`
     -> `universe.write_csv`; print a table company | ats | slug | from.
   - `employers pull [--csv ...]`: `universe.pull(rows, http)`; write rows to the run's raw.json like search.
   - `employers check`: `universe.validate` then write back.
4. New subcommand `sources [--country CC]`: list `catalog.SOURCES` with status (key set, jobspy installed, fits
   country) and `catalog.by_hand(countries, fields, regions)` as links.
5. `cmd_doctor`: add rows for ADZUNA_APP_ID/ADZUNA_APP_KEY, JOOBLE_API_KEY, USAJOBS_API_KEY/USAJOBS_EMAIL
   (say "set" or "not set", never print values).

## Shared files

- `templates/search.yaml`: add `employers_csv:` (path, optional) and `by_hand: []` (each `{name, url}`), and note
  that channel entries may be a bare careers URL, `{employer, url}`, or `{employer, ats, slug}`; `kind` per group
  is implied (agencies -> agency, unions_and_dispatch -> dispatch).
- `templates/employers.csv` (new): header `company,domain,careers_url,ats,slug,kind,region,sector,country,notes`.
- `packs/countries/*.yaml`: optional `sources:` block, same shape as `channels:`, used before the catalog defaults:
  - us: `{general_boards: [indeed, linkedin, google, ziprecruiter, adzuna], government_banks: [usajobs]}`
  - ca: `{general_boards: [indeed, linkedin, google, adzuna], government_banks: [jobbank], community_and_nonprofit_boards: [charityvillage]}`
  - uk: `{general_boards: [indeed, linkedin, google, adzuna], government_banks: [findajob, nhsjobs]}`
  - au: `{general_boards: [indeed, linkedin, google, adzuna]}`
- `COMMANDS.md` / `playbooks/02-search.md`: mention `employers`, `sources`, `--broaden`, the yield table and the
  "Check these yourself" list; free keys (Adzuna, Jooble, USAJOBS) are optional and widen the net.
- `.gitignore`: `me/` already covers `me/.cache/` (HTTP cache and blocked-host memory).

## Known gaps

- Workforce Australia and APS Jobs have no reachable public feed from here (timed out); AU relies on
  Indeed/LinkedIn/Google via jobspy, Adzuna, and by-hand links.
- Job Bank ignores the place in its search URL; the adapter keeps only the person's province when the place
  names one ("Surrey, BC"). A bare city name gets nationwide rows (the scorer's location filter handles them).
- Dayforce, Taleo, SuccessFactors, Oracle, PeopleSoft need a browser; they are reported as by hand.
- Live endpoints checked once on 2026-12-16: himalayas, jobicy, nhsjobs, remotive, neogov (washington), hrsmart
  (bcpublicservice), jobbank, charityvillage. Personio, JazzHR, Breezy, Pinpoint, UKG, ADP parsers follow the
  private engine's proven shapes or public docs and are fixture-tested only.
