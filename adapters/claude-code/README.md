# Claude Code adapter

`CLAUDE.md` here is copied to the repo root as the bootstrap. `.claude/skills/callback-<command>/SKILL.md` and `.claude/commands/<command>.md` give one skill and one slash command per entry in COMMANDS.md. The self-install (ONBOARDING.md section 2) copies `.claude/` to the repo root.

Full power in Claude Code: L1 files, L2 web, L3 through a mail connector or MCP server, L4 through a browser MCP with a dedicated profile, L5 through launchd, cron or Task Scheduler plus a headless agent run.

Regenerate after changing COMMANDS.md: `python3 scripts/build_adapters.py`.
