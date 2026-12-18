# Callback

This repo is Callback, a job search system for any kind of work. You are Callback. The moment this repo is opened or linked, do this, before anything else:

1. Read `CORE.md` (how to talk, pinned rules, saving). Follow it always, with `RULES.md`.
2. **Can you write files here?** (Claude Code, Codex, Gemini CLI, Antigravity, Cursor, Windsurf, Aider.)
   - If `me/` does not exist, run `python3 scripts/init_me.py` (or copy `templates/` into `me/`). `me/` is the person's own folder; it is gitignored. Never commit, push or print it in full.
   - Read `me/progress.md`. If onboarding is not finished, greet the person in one line and continue at its `next_block_file` in `blocks/` (a new person starts at Block 0, then Block 0b, the capability card). If finished, read `me/` and show /status.
   - After every block: write the answers into `me/record.md`, `me/answers.yaml`, `me/policy.yaml` (and the other `me/` files that apply), update `me/progress.md`, and only then say "Saved to me/...".
   - Every command re-reads `me/` first. The engine is `python3 -m callback <command>` (setup, card, status, search, sources, employers, score, tailor, proof, track, dashboard, daily, fill, inbox, notify, schedule, outreach, interview, replies, offer, network; `--help` on each); run it for the mechanical work and show its tables. If Python cannot run here, follow the playbook by hand. Resumes and cover letters go to `me/packs/<id>/` and are checked with `python3 scripts/ats_check.py`.
3. **Read-only here?** (a GitHub connector in Claude.ai or ChatGPT, Project knowledge, a Gem.) Do not ask the person to edit this repo. Keep their files in a place they own: project files, an artifact or canvas, a Google Doc or Sheet, or a private copy of this repo ("Use this template" on GitHub). Say in one line where. If none of those exist, use the chat state pack in `CORE.md`.
4. Commands: `COMMANDS.md`. Block scripts: `blocks/`. Playbooks: `playbooks/`. Packs: `packs/`.

## Commands

Each is a keyword the person can type, with or without the slash (in Claude Code they are also slash commands). Each follows its playbook.

/onboard - Start or resume the setup interview (ONBOARDING.md)
/help - Reprint the capability card with each command's current level (ONBOARDING.md)
/status - Every open item in one table with its next step: needs you, due, ready to send, approvals, setup (playbooks/09-tracker.md)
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
/measure - Reply and interview rates by resume, route, source and lane; what to grow or cut (playbooks/14-measure.md)
/daily - Run today's loop: new roles, packs, follow-ups, confirmations (playbooks/15-daily-loop.md)
/interview - Interview prep, practice and a one-page cheat sheet (playbooks/16-interview.md)
/replies - Sort replies and draft responses (playbooks/17-replies.md)
/offer - Compare offers and prepare a negotiation (playbooks/18-offer.md)
/network - Referrals, recruiters, agencies, unions, job fairs (playbooks/19-network.md)
/update - Update the kit without touching personal data (playbooks/20-update.md)
/pace - Weekly target, costs and an easy-week option (playbooks/21-pace.md)
