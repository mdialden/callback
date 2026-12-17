#!/usr/bin/env python3
"""Create the person's own folder `me/` from templates/ (stdlib only, idempotent).

Run from the repo root:  python3 scripts/init_me.py [--dir me]
Never overwrites a file that already exists. `me/` is gitignored: it never goes into the repo.
"""
from __future__ import annotations

import argparse
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
COPY = ["record.md", "answers.yaml", "policy.yaml", "search.yaml", "facts.yaml", "tracker.csv", "tracker-events.csv", "employers.csv"]
PROGRESS = """# Progress
SYNTHETIC-SAFE: this file holds no personal facts, only where onboarding stands.

next_block: 0
next_block_file: blocks/00-how-you-work.md
done: []
onboarding_finished: no
storage: files (me/)

## Pinned rules (re-read every session)
- No example answers. One block at a time (one question at a time for step by step).
- Consents are the person's: refuse to decide them, even if asked.
- "Skip for now" goes to needs_you; never a filter or dealbreaker.
- Never assume location.
- Say "saved" only after a real file write.
- Facts only: every resume line traces to me/record.md; headline = a title held; no posting-only skills; no placeholders.
- Print each block's heading and questions word for word from blocks/.
- The person presses Submit, Send and Accept.
"""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default="me")
    a = ap.parse_args()
    me = ROOT / a.dir
    made = []
    for sub in ["packs", "runs", "proof"]:
        (me / sub).mkdir(parents=True, exist_ok=True)
    for name in COPY:
        dst = me / name
        if not dst.exists():
            shutil.copy(ROOT / "templates" / name, dst)
            made.append(name)
    extra = {"progress.md": PROGRESS, "log.md": "# Log\n\nOne line per action: date, command, what changed.\n"}
    for name, text in extra.items():
        dst = me / name
        if not dst.exists():
            dst.write_text(text)
            made.append(name)
    print(f"{a.dir}/ ready" + (f"; created {', '.join(made)}" if made else "; nothing to create (already set up)"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
