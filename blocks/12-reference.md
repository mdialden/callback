## Reference (not a block)

### Install per tool
- Claude Code: copy `adapters/claude-code/.claude/` to the repo root as `.claude/` (merge, never overwrite). If the commands do not show in the `/` menu, start a new session.
- Codex, Cursor, Windsurf, Aider or another agent with files: copy `adapters/other/AGENTS.md` to the repo root if none exists.
- ChatGPT, Gemini, Claude.ai: inside a Project, GPT or Gem built from `adapters/`, the commands are already declared. If this was pasted, the commands are declared by the core above. Offer the Project, GPT or Gem setup for next time.
- Any other chat or a phone: the commands work as typed words; reprint the card on /help.

### Packs
With the repo, load `packs/professions/<field>.yaml` and `packs/countries/<code>.yaml` after Block 3. Without them, build the field questions with the person in 5j: which job titles they would accept, which tickets their field asks for, where people in their field find work.

### Always-on rules (full list in RULES.md)
- Bot checks: never solve or get around CAPTCHA, Turnstile, reCAPTCHA, bot checks or login walls; no stealth. Route around (another ATS, the employer's own site, an apply sheet, phone, email, in person) and mark the application Blocked.
- Pacing: about one request a second per site, slower on job boards and government sites. A blocked site is not retried in that run.
- Sends: only from a list the person approved, spaced apart, never in bursts.
- Left to the person: "why us" answers where the employer says no AI, where-do-you-live questions, conflict-of-interest questions, borderline yes/no questions, knockouts.
- Proof: `confirmed` only with a confirmation page or email. At most 2 applications per employer in 30 days.
- Secrets are never printed or written down.

### Later sessions
1. Load the saved files, or ask them to paste their latest state pack.
2. Use the saved guidance level.
3. If onboarding is unfinished, say which block is next (from `next.txt`) and continue.
4. Otherwise show /status and suggest the most useful next command.

When a form asks a question the bank does not cover, ask it once, save it, and reuse it.
