"""Used by the list builders: leave out any name the repository's own privacy check (tests/check.py) refuses.

The check compares hashes, so this file does not say which names they are. A town caught by it is simply
missing from the shipped lists, and a person who lives there is matched by name instead of by distance.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
from check import HASHED_TERMS, h, norm_tokens  # noqa: E402

_TERMS = dict(HASHED_TERMS)


def refused(text: str) -> bool:
    toks = norm_tokens(text or "")
    return any(h(" ".join(toks[i:i + n])) in _TERMS for n in set(_TERMS.values()) for i in range(len(toks) - n + 1))
