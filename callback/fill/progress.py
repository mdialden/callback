"""Progress log for a fill session, so lost or closed tabs can be refilled.

me/runs/<date>/_fill/progress.jsonl   one line per attempt (no answer values, no passwords)
me/runs/<date>/_fill/PROGRESS.md      the latest state per role, rewritten after every role
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from .. import paths

KEEP = ("id", "company", "title", "url", "final_url", "ats", "route", "tab", "verdict", "reasons", "notes",
        "filled", "fields", "steps", "account_secret_name", "quirk")


def default_dir(day: str | None = None) -> Path:
    return paths.me("runs", day or datetime.now().strftime("%Y-%m-%d"), "_fill")


class Progress:
    def __init__(self, folder: Path | None = None):
        self.dir = Path(folder) if folder else default_dir()
        self.jsonl = self.dir / "progress.jsonl"
        self.md = self.dir / "PROGRESS.md"

    def record(self, result: dict) -> dict:
        self.dir.mkdir(parents=True, exist_ok=True)
        rec = {k: result.get(k) for k in KEEP if k in result}
        rec["at"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        with self.jsonl.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec) + "\n")
        self.write_md()
        return rec

    def entries(self) -> list[dict]:
        if not self.jsonl.is_file():
            return []
        out = []
        for line in self.jsonl.read_text(encoding="utf-8").splitlines():
            try:
                out.append(json.loads(line))
            except ValueError:
                continue
        return out

    def latest(self) -> dict[str, dict]:
        last: dict[str, dict] = {}
        for e in self.entries():
            if e.get("id") is not None:
                last[str(e["id"])] = e
        return last

    def mark(self, rid: str, verdict: str, note: str = "") -> None:
        cur = self.latest().get(str(rid))
        if cur:
            self.record({**cur, "verdict": verdict, "reasons": [note] if note else cur.get("reasons", [])})

    def lost(self, open_tab_ids: set[str]) -> list[dict]:
        """Roles whose tab is no longer open and that still need the person (not submitted, not closed)."""
        out = []
        for e in self.latest().values():
            if e.get("verdict") in ("Submitted", "Skipped"):
                continue
            if any("posting closed" in r for r in e.get("reasons") or []):
                continue
            if not e.get("tab") or e["tab"] not in open_tab_ids:
                out.append(e)
        return out

    def write_md(self) -> None:
        rows = sorted(self.latest().values(), key=lambda e: ({"Just Submit": 0, "Needs you": 1, "Blocked": 2}.get(e.get("verdict"), 3), str(e.get("id"))))
        lines = ["# Fill progress", "", "Latest state per role. Lost a tab? Run `python3 -m callback fill refill`.", "",
                 "| # | Employer | Role | ATS | Status | Filled | Left for you | Tab | Updated |", "|---|---|---|---|---|---|---|---|---|"]
        for e in rows:
            left = "; ".join(e.get("reasons") or []) or "-"
            lines.append(f"| {e.get('id')} | {e.get('company') or ''} | {e.get('title') or ''} | {e.get('ats') or ''} | {e.get('verdict')} | "
                         f"{e.get('filled', 0)}/{e.get('fields', 0)} | {left.replace('|', '/')} | {(e.get('tab') or '-')[:8]} | {e.get('at', '')} |")
        self.md.write_text("\n".join(lines) + "\n", encoding="utf-8")
