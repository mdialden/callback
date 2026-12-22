# Commands

One registry for every harness. The adapters and the self-install read this table. `Lowest` is the permission level the command needs to be useful at all. `Full` is the level where it does the most.

| Command | Playbook | What it does | Lowest | Full |
|---|---|---|---|---|
| /onboard | ONBOARDING.md | Install Callback, get the first real jobs, then set up the rest one step at a time | L0 | L1 |
| /help | ONBOARDING.md | Reprint the capability card with each command's current level | L0 | L0 |
| /status | playbooks/09-tracker.md | Every open item in one table with its next step: needs you, due, ready to send, approvals, setup | L0 | L1 |
| /record | playbooks/01-record.md | Build, check and upgrade the record everything else is drawn from | L0 | L2 |
| /search | playbooks/02-search.md | Find openings across every channel that fits the person's field | L0 | L2 |
| /score | playbooks/03-score.md | Score and pick the roles worth applying to | L0 | L2 |
| /tailor | playbooks/04-tailor.md | Make a resume and cover letter for one role, checked against the record | L0 | L1 |
| /portfolio | playbooks/05-portfolio.md | Gather proof of work: photos, tickets, letters, case studies, a site | L0 | L2 |
| /research | playbooks/06-research.md | A short brief on the employer and the role | L0 | L2 |
| /answers | playbooks/07-answers.md | Fill the answer bank and answer screening questions | L0 | L0 |
| /fill | playbooks/08-tab-fill.md | Apply to picked roles in one go ("apply to these", "the top five", "finish the stuck ones", "I submitted those"): forms filled, files attached, Submit left to the person; or an apply sheet, call script or walk-in kit | L0 | L4 |
| /track | playbooks/09-tracker.md | Set up and update the tracker | L0 | L1 |
| /inbox | playbooks/10-email.md | Connect and read job email: confirmations, replies, login codes; draft follow-ups | L3 | L3 |
| /notify | playbooks/11-notify.md | Alerts for new top matches, follow-ups due and good replies | L0 | L5 |
| /outreach | playbooks/12-outreach.md | Messages to hiring managers and recruiters from an approved queue | L0 | L5 |
| /schedule | playbooks/13-schedule.md | Run the whole morning on a timer: search, email, drafts, briefing; with a kill switch | L5 | L5 |
| /measure | playbooks/14-measure.md | Reply and interview rates by resume, route, source and lane; what to grow or cut | L0 | L1 |
| /daily | playbooks/15-daily-loop.md | Go through today's briefing: replies, new roles, follow-ups, dates | L0 | L5 |
| /interview | playbooks/16-interview.md | Interview prep, practice and a one-page cheat sheet | L0 | L2 |
| /replies | playbooks/17-replies.md | Sort replies and draft responses | L0 | L3 |
| /offer | playbooks/18-offer.md | Compare offers and prepare a negotiation | L0 | L2 |
| /network | playbooks/19-network.md | Referrals, recruiters, agencies, unions, job fairs | L0 | L5 |
| /update | playbooks/20-update.md | Update the kit without touching personal data | L1 | L1 |
| /pace | playbooks/21-pace.md | Weekly target, costs and an easy-week option | L0 | L1 |

## Engine commands

The slash commands run these for the mechanical work: `callback <command>`. If the shell does not know `callback` yet, `scripts/cb <command>` in this folder is the same (`scripts\cb` on Windows). Each has `--help`. Where it is not installed, follow the playbook by hand; the result is the same files in `me/`.

| Slash command | Engine |
|---|---|
| /onboard | `next [--json] [--all] [--guide] [--later STEP] [--now STEP]` (tests every setup step for real and gives the one thing to do); `essentials --work "..." --place "..." --mode onsite\|hybrid\|remote\|any [--country] [--level]` (the three questions; without options it asks them in the terminal); `setup` (the whole list); `init` (make `me/`) |
| /help | `connect` (what is connected), `connect ai [claude-desktop\|codex\|gemini\|cursor] [--yes]` (add Callback to another AI tool), `mcp` (the tools for AI tools; started by the AI tool itself through .mcp.json); `card [--level step_by_step\|some_help\|just_do_it]` (capability card and your permission levels), `repair [--check] [--offline] [--json]` (test every part, fix what can be fixed, explain the rest); `doctor` (what works here, keys set or not, PDF maker, password manager), `packs [show <id>]`, `sources [--country CC]` |
| /status | `status [--level ...]` (every open item with the exact next step: needs you, due, ready to send, approvals, setup left), `dashboard [--open]`, `digest [--print]` |
| /search | `search [--broaden] [--tiers core,near,wide] [--min-kept N] [--only a,b] [--workers N] [--details N]`; `sources`; `employers build\|pull\|check [--csv me/employers.csv]`; `employers pull --browser` (Dayforce portals, read only); `employers signals [--days N]` (funding, new-office and growth signals; no posting yet) |
| /score | `score [--limit N] [--show-dropped]` (writes selected.json, rejected.json, dropped.json) |
| /tailor | `tailor <id> [--posting file] [--style classic\|modern\|compact] [--pages N] [--no-pdf]`; `tailor <id> --cover-edited` (after editing cover.md: claims check again, remake cover files); `ats <file> [--posting f] [--record me/record.md] [--pdf f] [--expect a,b] [--json]`; `ats --templates` |
| /portfolio | `proof [--no-pdf]` (rows with "Cleared for sharing: yes" only) |
| /answers | `answers "<question>" [--kind] [--options "a\|b"] [--country] [--region] [--lane] [--company] [--pay] [--referrer]` |
| /fill | `apply [ids] [--top N] [--answers JSON] [--submitted [ids]] [--again] [--watch] [--status] [--practice] [--sign-in <id or site>] [--json]` (L4; the whole way from a picked role to a filled form, playbook 08); one tab by hand: `fill kit <id> [--route online\|email\|phone\|walk_in\|paper\|agency]`; `fill [run] [ids] [--max N] [--yes]` (L4); `fill status`; `fill refill`; `fill done <id>`; `fill accounts`; tabs method (L4): `fill tab <id> [--port P] [--no-live]`, `fill dump`, `fill set <id> <actions>`, `fill file`, `fill text`, `fill secret <name>`, `fill nav`, `fill opts`, `fill indeed-check`; `fill live <id> [--answers F]` (questions still empty, answered from your record by your own AI; with no headless AI it writes a questions file for the agent); `fill next <id>` (carry on in the open tab: Workday page by page up to Review); `fill run --max-tabs N --retries N` (open-tab cap, crash recovery); `fill route [ids] [--url U]` (how each role is applied to by its form system, and why; `fill run` routes on its own); `fill jobbank [ids]` (Job Bank at 20 s+ a page: how-to-apply emails become email drafts, one Direct Apply staged) |
| /track | `track [list\|add\|update\|verify\|sync\|export\|import]`; `track update <id> --set status=submitted`; `track verify <id> --proof "..." [--kind email\|page\|screenshot]` |
| /inbox | `connect email <address> [--route app-password\|google\|microsoft\|chat]` (the steps for their provider, then a window asks for the secret; proved by a read-only sign-in), `connect check`, `connect --remove`; `inbox [--source files\|imap\|gmail\|outlook] [--days N] [--follow-days N]`; `inbox codes [--minutes 15] [--sender ats]`. Each message applies once (me/runs/inbox-seen.json); kinds include request, auto-reply and job_ad (adverts from job sites, never counted as a reply); `inbox --add <file.json>` (emails that your own mail connector read in the chat) |
| /notify | `connect alerts desktop\|phone\|slack\|discord\|telegram`; `notify [--channel ...]`, `notify --dry-run` (what would go where; sends nothing), `notify --test`, `notify --status` (setting names only) |
| /outreach | `outreach list\|draft\|edit\|approve\|open\|sent\|drop\|summary\|send [--go]` (`--kind message\|follow_up\|connect`). `open` shows an approved draft in the person's own mail, filled in; they press Send; `sent` writes that down. `send --go` sends by itself only with a mail server set up (`CALLBACK_SMTP_*`) |
| /schedule | `schedule plan\|install [--dry-run\|--yes] [--hour H] [--minute M]\|status\|remove\|stop\|start [--evening HH:MM] [--outreach HH:MM] [--kind launchd\|systemd\|cron\|schtasks]` |
| /daily | `briefing [show\|write\|drafts\|documents] [--no-ai]` (today's briefing in me/briefing/; the word drafts writes follow-ups and replies as drafts); `daily [--packs N]` (search and score now); on the timer `daily --scheduled` does everything, `daily --scheduled --evening` only email, drafts and the briefing |
| /interview | `interview <id> [--format phone\|video\|in_person\|working\|panel\|skills_test]` |
| /replies | `replies`; `replies draft <id> --kind interview\|assessment\|offer\|rejection\|recruiter\|follow_up\|reschedule\|withdraw\|accept\|decline` |
| /offer | `offer <file.yaml> [--counter <name>] [--ask N]` |
| /network | `network [list\|add\|update\|due\|draft]` (people asked go to me/network.csv) |
| /measure | `measure [--json] [--save]` (reply and interview rates by role family, resume variant, route, source, lane, tier, job system and age; matured rows only; grow or cut only at n >= 20; replies from the tracker and its event log; a one-line summary shows in `status`, the tables on `dashboard`) |
| /pace | `pace` |
| /update | Run the installer again (it keeps `me/`), then `repair`; `uninstall [--yes] [--delete-my-files]` takes Callback off this computer |

Live answers use the person's own AI command line, never a service of Callback's: `CALLBACK_AI` (claude, codex, gemini, agent, off; default the first one installed, else agent), or `CALLBACK_AI_CMD` (any command; the prompt goes to its stdin), `CALLBACK_AI_MODEL`.

Optional free keys widen the search (environment variables, never in files): `ADZUNA_APP_ID` + `ADZUNA_APP_KEY`, `JOOBLE_API_KEY`, `USAJOBS_API_KEY` + `USAJOBS_EMAIL`. Alerts and mail keep their secrets in the password store of the computer (`callback connect`); `CALLBACK_*` variables still work and come first (playbooks 10 and 11).

## Talking style

Every command follows the person's guidance level (`preferences.guidance_level` in answers.yaml, with per-area overrides). See "How to talk to the person" in ONBOARDING.md. "Explain more" and "less detail" change it at any time.
