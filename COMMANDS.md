# Commands

One registry for every harness. The adapters and the self-install read this table. `Lowest` is the permission level the command needs to be useful at all. `Full` is the level where it does the most.

| Command | Playbook | What it does | Lowest | Full |
|---|---|---|---|---|
| /onboard | ONBOARDING.md | Start or resume the setup interview | L0 | L0 |
| /help | ONBOARDING.md | Reprint the capability card with each command's current level | L0 | L0 |
| /status | playbooks/09-tracker.md | One full status table: builds, setup and logins, small asks, deadlines | L0 | L1 |
| /record | playbooks/01-record.md | Build, check and upgrade the record everything else is drawn from | L0 | L2 |
| /search | playbooks/02-search.md | Find openings across every channel that fits the person's field | L0 | L2 |
| /score | playbooks/03-score.md | Score and pick the roles worth applying to | L0 | L2 |
| /tailor | playbooks/04-tailor.md | Make a resume and cover letter for one role, checked against the record | L0 | L1 |
| /portfolio | playbooks/05-portfolio.md | Gather proof of work: photos, tickets, letters, case studies, a site | L0 | L2 |
| /research | playbooks/06-research.md | A short brief on the employer and the role | L0 | L2 |
| /answers | playbooks/07-answers.md | Fill the answer bank and answer screening questions | L0 | L0 |
| /fill | playbooks/08-tab-fill.md | Prepare each application: apply sheet, call script, walk-in kit, or filled browser tab | L0 | L4 |
| /track | playbooks/09-tracker.md | Set up and update the tracker | L0 | L1 |
| /inbox | playbooks/10-email.md | Read job email: confirmations, replies, login codes; draft follow-ups | L3 | L3 |
| /notify | playbooks/11-notify.md | Alerts for new top matches, follow-ups due and good replies | L0 | L5 |
| /outreach | playbooks/12-outreach.md | Messages to hiring managers and recruiters from an approved queue | L0 | L5 |
| /schedule | playbooks/13-schedule.md | Run search and scoring on a timer, with a kill switch | L5 | L5 |
| /measure | playbooks/14-measure.md | Reply rate by role family and source; what to grow or cut | L0 | L1 |
| /daily | playbooks/15-daily-loop.md | Run today's loop: new roles, packs, follow-ups, confirmations | L0 | L5 |
| /interview | playbooks/16-interview.md | Interview prep, practice and a one-page cheat sheet | L0 | L2 |
| /replies | playbooks/17-replies.md | Sort replies and draft responses | L0 | L3 |
| /offer | playbooks/18-offer.md | Compare offers and prepare a negotiation | L0 | L2 |
| /network | playbooks/19-network.md | Referrals, recruiters, agencies, unions, job fairs | L0 | L5 |
| /update | playbooks/20-update.md | Update the kit without touching personal data | L1 | L1 |
| /pace | playbooks/21-pace.md | Weekly target, costs and an easy-week option | L0 | L1 |

## Talking style

Every command follows the person's guidance level (`preferences.guidance_level` in answers.yaml, with per-area overrides). See "How to talk to the person" in ONBOARDING.md. "Explain more" and "less detail" change it at any time.
