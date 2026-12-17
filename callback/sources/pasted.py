"""Turn postings the person pasted (or saved as text files) into rows, so L0 works with no web access."""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

from .base import make_row

FIELD = re.compile(r"^(title|job title|position|company|employer|location|where|pay|salary|wage|url|link|posted|closes?)\s*:\s*(.+)$", re.I)


def parse_text(text: str, source: str = "pasted") -> dict:
    meta: dict[str, str] = {}
    body = []
    for line in text.splitlines():
        m = FIELD.match(line.strip())
        if m and len(meta) < 10:
            meta[m.group(1).lower()] = m.group(2).strip()
        else:
            body.append(line)
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    title = meta.get("title") or meta.get("job title") or meta.get("position") or (lines[0] if lines else "")
    company = meta.get("company") or meta.get("employer") or ""
    url = meta.get("url") or meta.get("link") or ""
    if not url:
        m = re.search(r"https?://\S+", text)
        url = m.group(0) if m else ""
    rid = hashlib.sha1(text.encode()).hexdigest()[:10]
    return make_row(source, company=company, title=title, location=meta.get("location") or meta.get("where") or "",
                    url=url, posted_at=meta.get("posted"), description="\n".join(body).strip(), ats="pasted",
                    pay=meta.get("pay") or meta.get("salary") or meta.get("wage"), req_id=rid)


def load_dir(folder: Path) -> list[dict]:
    if not folder.is_dir():
        return []
    return [parse_text(p.read_text(encoding="utf-8", errors="replace")) for p in sorted(folder.glob("*.txt")) + sorted(folder.glob("*.md"))]
