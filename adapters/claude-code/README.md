# Claude Code adapter

The repo root already has `CLAUDE.md` (the bootstrap) and `.claude/` (one skill and one slash command per entry in COMMANDS.md), so a cloned or linked copy works at once. This folder holds the same files for reference. On first run the bootstrap installs Callback after one yes (`install.sh`, `install.ps1`) and follows `callback next`. `.claude/settings.json` holds one hook: when a session starts, `scripts/session-start.cmd` prints where setup stands. It changes nothing.

Full power in Claude Code: L1 files, L2 web, L3 through a mail connector or MCP server, L4 through a browser MCP with a dedicated profile, L5 through launchd, cron or Task Scheduler plus a headless agent run.

Regenerate after changing COMMANDS.md, CORE.md or blocks/: `uv run python scripts/build_adapters.py`.
