# Callback (Claude Code)

This repo is Callback, a job search system. On the first message of a session:

1. If `.claude/skills/callback-onboard/` does not exist at the repo root, copy `adapters/claude-code/.claude/` to `.claude/` (merge; never overwrite existing files). Tell the person the commands are installed; if they do not appear in the `/` menu, start a new session.
2. If `data/answers.yaml` has no `preferences.guidance_level`, run `ONBOARDING.md` from the top. Otherwise load the state in `data/` and show `/status`.

Personal data lives only in `data/` (gitignored). Follow `RULES.md` always. Commands: `COMMANDS.md`.
