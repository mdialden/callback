# Integration: apply (callback/fill/**)

## callback/cli.py
1. Parser: replace the four `p["fill"].add_argument(...)` lines with
   `from .fill.cli import add_arguments as fill_args; fill_args(p["fill"])`.
   This gives `fill [run|refill|status|kit|done|accounts] [ids...] --max --headless --yes --route --port`.
   Plain `fill 3 4` still means `fill run 3 4`.
2. `cmd_fill`: replace its body with
   ```python
   if not need_me():
       return 1
   from .fill.cli import main as fill_main
   return fill_main(a, out=out)
   ```
3. `COMMANDS["fill"]` text: "Prepare applications: apply sheets, kits, or filled browser tabs; you press Submit".

## COMMANDS.md (/fill)
- `fill` or `fill run [ids]`: open and fill tabs for ready roles (L4); prints the Just Submit / Needs you / Blocked table.
- `fill refill [ids]`: reopen tabs that were closed or lost (progress log).
- `fill status`: latest state per role (`me/runs/<date>/_fill/PROGRESS.md`).
- `fill kit <id> [--route online|email|phone|walk_in|paper|agency]`: writes `me/packs/<id>/apply/`
  (apply-sheet.md always; plus email-draft.md + .eml, call-script.md, walk-in-kit.md, paper-form.md or agency.md).
- `fill done <id>`: mark a tab submitted in the progress log.
- `fill accounts`: shows the password manager and account consent in use.

## templates/answers.yaml (new keys the filler reads)
```yaml
permissions:                 # L1..L5: yes | no (Block 8)
  L4:
accounts:                    # Block 8, L4 accounts
  consent:                   # per_account | per_family | no
  families: []               # ATS families they said yes to, e.g. workday
  employers: []              # employers they said yes to
secrets:                     # Block 9
  password_manager:          # bitwarden | 1password | keychain | secret-tool | command
  vault:                     # optional vault/collection name (1Password)
```
blocks/08-permissions.md: write the account answer to `accounts`. blocks/09-secrets.md: write the manager to
`secrets.password_manager`, and say the CLI must be installed and signed in (bw unlocked with BW_SESSION, `op signin`).

## playbooks/08-tab-fill.md
- Under "ATS notes" add one line: "The filler reads these as data from `callback/fill/quirks.json`
  (hosts, iframe, bot check, account, consent gate, unlabeled files, parser junk, multi-step, next buttons,
  signed-in session, closed signals). Add a new quirk there, not in code."
  Suggested extra ATS lines to add to the list (already in quirks.json): Paycor (iframe, parser ticks "current
  employer" on every job), SmartRecruiters (page-2 "pick the answer that follows these instructions" is a human
  check, theirs), Airtable forms (drop zone refuses automated upload), discovered.ai (parser re-adds entries).
- Progress log path is `me/runs/<date>/_fill/PROGRESS.md` (+ `progress.jsonl`); refill with `fill refill`.
- Kits live in `me/packs/<id>/apply/`.
- Guard summary: every click and key press is checked; final/legal buttons, terms boxes, submit-type buttons
  that are not Next/Continue, and Enter outside a dropdown are refused (callback/fill/guard.py).

## Tracker
Statuses written after a run: ready (Just Submit), needs_you, blocked; `needs_you` holds the reasons;
`account_secret_name` gets the vault item name when an account form was filled (never the password).

## tests/check.py
Nothing required. If it scans for personal data, include `callback/fill/quirks.json` and
`tests/unit/fixtures/fill/` (both synthetic).
