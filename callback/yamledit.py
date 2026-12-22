"""Change a few values in one of the person's YAML files and leave every other line, comment and answer as it is."""
from __future__ import annotations

import json
import re
from pathlib import Path

from . import yamlite


def _inline(v) -> str:
    """A value on one line, in a form both YAML readers take."""
    if v is None:
        return ""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, list):
        return "[" + ", ".join(_inline(x) for x in v) + "]"
    if isinstance(v, dict):
        return "{" + ", ".join(f"{k}: {_inline(x)}" for k, x in v.items()) + "}"
    if isinstance(v, (int, float)):
        return str(v)
    s = str(v)
    return s if s == "yes" or re.fullmatch(r"[a-z][a-z_-]{3,}", s) else json.dumps(s, ensure_ascii=False)


def _span(lines: list[str], start: int, stop: int, indent: int, key: str) -> tuple[int, int] | None:
    """[first, last) lines of `key:` at this indent, with everything nested under it."""
    head = re.compile(rf"^ {{{indent}}}{re.escape(key)}\s*:(\s|$)")
    for i in range(start, stop):
        if head.match(lines[i]):
            j = i + 1
            while j < stop:
                ln = lines[j]
                if ln.strip() and not ln.lstrip().startswith("#"):
                    ind = len(ln) - len(ln.lstrip())
                    if ind < indent or (ind == indent and not ln.lstrip().startswith("- ")):
                        break
                j += 1
            while j > i + 1 and (not lines[j - 1].strip() or lines[j - 1].lstrip().startswith("#")):
                j -= 1  # blank lines and comments after it belong to what follows
            return i, j
    return None


def set_value(text: str, path: tuple[str, ...], value) -> str:
    lines = text.splitlines()
    start, stop = 0, len(lines)
    for depth, key in enumerate(path):
        sp = _span(lines, start, stop, 2 * depth, key)
        last = depth == len(path) - 1
        if sp is None:
            pad = "  " * depth
            new = [f"{'  ' * d}{k}:" for d, k in list(enumerate(path))[depth:-1]] + [f"{'  ' * (len(path) - 1)}{path[-1]}: {_inline(value)}"]
            at = start if depth else len(lines)
            if depth and not pad:
                at = len(lines)
            lines[at:at] = new
            break
        if last:
            m = re.search(r"\s+#.*$", lines[sp[0]])
            note = m.group(0) if m and sp[1] == sp[0] + 1 else ""
            lines[sp[0]:sp[1]] = [f"{'  ' * depth}{key}: {_inline(value)}".rstrip() + note]
        else:
            start, stop = sp[0] + 1, sp[1]
    return "\n".join(lines) + "\n"


def _get(d, path):
    for k in path:
        d = d.get(k) if isinstance(d, dict) else None
    return d


def _same(a, b) -> bool:
    return a == b or (b == "yes" and a is True)


def update(path: Path, changes: dict[tuple, object]) -> None:
    """Apply the changes, read the file back, and only then replace it. Falls back to rewriting the whole file (keeping a
    copy next to it) when the person's file has a layout this cannot edit line by line."""
    path = Path(path)
    text = path.read_text(encoding="utf-8") if path.is_file() else ""
    before = yamlite.loads(text) if text.strip() else {}
    if not isinstance(before, dict):
        raise ValueError(f"{path.name} is not valid YAML (expected settings, found something else)")
    want = json.loads(json.dumps(before, default=str))
    for p, v in changes.items():
        d = want
        for k in p[:-1]:
            if not isinstance(d.get(k), dict):
                d[k] = {}
            d = d[k]
        d[p[-1]] = v
    new = text
    for p, v in changes.items():
        new = set_value(new, p, v)
    try:
        after = json.loads(json.dumps(yamlite.loads(new), default=str))
        good = all(_same(_get(after, p), v) for p, v in changes.items())
        for p in changes:  # everything else must be untouched
            for side in (after, want):
                d = side
                for k in p[:-1]:
                    d = d.get(k) or {}
                d.pop(p[-1], None)
        good = good and _strip(after) == _strip(want)
    except Exception:  # noqa: BLE001
        good = False
    if not good:
        path.with_name(path.name + ".before").write_text(text, encoding="utf-8")
        for p, v in changes.items():
            d = before
            for k in p[:-1]:
                if not isinstance(d.get(k), dict):
                    d[k] = {}
                d = d[k]
            d[p[-1]] = v
        new = yamlite.dump(before)
    tmp = path.with_name(path.name + ".new")
    tmp.write_text(new, encoding="utf-8")
    tmp.replace(path)


def _strip(d):
    """Empty and missing count as the same."""
    if isinstance(d, dict):
        return {k: s for k, v in d.items() if (s := _strip(v)) not in (None, {}, [])}
    return d
