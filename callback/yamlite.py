"""YAML in and out. Uses PyYAML when installed; otherwise a small parser for the subset Callback
writes and reads: block maps, block lists, flow {a: 1, b: [x, y]} and [..], quoted and plain
scalars, comments, and `|` / `>` block text. Not a full YAML parser; enough for me/ files.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

try:  # pragma: no cover - exercised when PyYAML is installed
    import yaml as _yaml
except Exception:  # noqa: BLE001
    _yaml = None

_Loader = None
if _yaml is not None:  # pragma: no cover
    class _Loader(_yaml.SafeLoader):  # type: ignore[no-redef]
        """Safe loading, but only true/false/yes/no are booleans: ON (Ontario), NO (Norway) and Off stay text
        when written in capitals, matching the built-in reader."""

    _Loader.yaml_implicit_resolvers = {k: [(tag, rx) for tag, rx in v if tag != "tag:yaml.org,2002:bool"]
                                       for k, v in _yaml.SafeLoader.yaml_implicit_resolvers.items()}
    _Loader.add_implicit_resolver("tag:yaml.org,2002:bool", re.compile(r"^(?:true|True|TRUE|false|False|FALSE|yes|Yes|YES|no|No)$"),
                                  list("tTfFyYnN"))


def load_file(path: str | Path, default: Any = None) -> Any:
    p = Path(path)
    if not p.is_file():
        return {} if default is None else default
    try:
        data = loads(p.read_text(encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        raise ValueError(f"{p.name} is not valid YAML ({e}). Quote values that contain ': ', '#', commas inside "
                         f"[...] or {{...}}, or a leading '[' or '{{'; then run the command again.") from None
    return data if data is not None else ({} if default is None else default)


def loads(text: str, force_lite: bool = False) -> Any:
    if _yaml is not None and not force_lite:
        return _yaml.load(text, Loader=_Loader)
    return _Parser(text).parse()


def dump(data: Any) -> str:
    if _yaml is not None:
        return _yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=110)
    return "\n".join(_dump(data, 0)) + "\n"


def save_file(path: str | Path, data: Any) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(dump(data), encoding="utf-8")


# ---------------------------------------------------------------- dumper

_PLAIN = re.compile(r"^[A-Za-z0-9_./@+-][A-Za-z0-9_ ./@+()-]*$")
_RESERVED = {"yes", "no", "true", "false", "null", "~", "on", "off", ""}


def _scalar_out(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return str(v)
    s = str(v)
    if _PLAIN.match(s) and s.lower() not in _RESERVED and not re.match(r"^[-+]?\d", s) and not s.endswith(" "):
        return s
    return json.dumps(s, ensure_ascii=False)


def _dump(d: Any, ind: int) -> list[str]:
    pad = "  " * ind
    out: list[str] = []
    if isinstance(d, dict):
        if not d:
            return [pad + "{}"]
        for k, v in d.items():
            key = _scalar_out(k)
            if isinstance(v, (dict, list)) and v:
                out.append(f"{pad}{key}:")
                out.extend(_dump(v, ind + 1))
            elif isinstance(v, dict):
                out.append(f"{pad}{key}: {{}}")
            elif isinstance(v, list):
                out.append(f"{pad}{key}: []")
            else:
                out.append(f"{pad}{key}: {_scalar_out(v)}".rstrip())
    elif isinstance(d, list):
        for v in d:
            if isinstance(v, dict) and v:
                sub = _dump(v, ind + 1)
                out.append(pad + "- " + sub[0].strip())
                out.extend(sub[1:])
            elif isinstance(v, list) and v:
                out.append(pad + "-")
                out.extend(_dump(v, ind + 1))
            else:
                out.append(pad + "- " + (_scalar_out(v) if not isinstance(v, (dict, list)) else ("{}" if isinstance(v, dict) else "[]")))
    else:
        out.append(pad + _scalar_out(d))
    return out


# ---------------------------------------------------------------- parser

def _strip_comment(line: str) -> str:
    out, q = [], None
    for i, ch in enumerate(line):
        if q:
            out.append(ch)
            if ch == q and (q == "'" or line[i - 1] != "\\"):
                q = None
            continue
        if ch in "\"'" and (i == 0 or line[i - 1] in " :[{,-"):
            q = ch
        elif ch == "#" and (i == 0 or line[i - 1] in " \t"):
            break
        out.append(ch)
    return "".join(out).rstrip()


def _convert(s: str) -> Any:
    s = s.strip()
    if s == "" or s in ("~", "null", "Null", "NULL"):
        return None
    if s[0] in "\"'":
        if s[0] == '"':
            try:
                return json.loads(s)
            except ValueError:
                return s.strip('"')
        return s[1:-1].replace("''", "'")
    if s[0] in "[{":
        return _Flow(s).value()
    low = s.lower()
    if s in ("NO", "ON", "OFF"):
        return s  # Norway, Ontario: codes stay text
    if low in ("true", "yes"):
        return True
    if low in ("false", "no"):
        return False
    if re.fullmatch(r"[-+]?\d+", s) and not (len(s) > 1 and s.lstrip("+-").startswith("0")):
        return int(s)
    if re.fullmatch(r"[-+]?\d+\.\d+", s):
        return float(s)
    return s


class _Flow:
    def __init__(self, s: str):
        self.s, self.i = s, 0

    def value(self) -> Any:
        self._ws()
        c = self.s[self.i] if self.i < len(self.s) else ""
        if c == "{":
            return self._map()
        if c == "[":
            return self._list()
        return self._scalar(",]}")

    def _ws(self):
        while self.i < len(self.s) and self.s[self.i] in " \t\n":
            self.i += 1

    def _scalar(self, stops: str) -> Any:
        self._ws()
        if self.i < len(self.s) and self.s[self.i] in "\"'":
            q = self.s[self.i]
            j = self.i + 1
            while j < len(self.s) and not (self.s[j] == q and self.s[j - 1] != "\\"):
                j += 1
            raw = self.s[self.i:j + 1]
            self.i = j + 1
            return _convert(raw)
        j = self.i
        while j < len(self.s) and self.s[j] not in stops:
            j += 1
        raw = self.s[self.i:j]
        self.i = j
        return _convert(raw)

    def _list(self) -> list:
        self.i += 1
        out = []
        while True:
            self._ws()
            if self.i >= len(self.s) or self.s[self.i] == "]":
                self.i += 1
                return out
            if self.s[self.i] in "[{":
                out.append(self.value())
            else:
                out.append(self._scalar(",]"))
            self._ws()
            if self.i < len(self.s) and self.s[self.i] == ",":
                self.i += 1

    def _map(self) -> dict:
        self.i += 1
        out = {}
        while True:
            self._ws()
            if self.i >= len(self.s) or self.s[self.i] == "}":
                self.i += 1
                return out
            k = self._key()
            self._ws()
            if self.i < len(self.s) and self.s[self.i] in "[{":
                v = self.value()
            else:
                v = self._scalar(",}")
            out[k] = v
            self._ws()
            if self.i < len(self.s) and self.s[self.i] == ",":
                self.i += 1

    def _key(self) -> str:
        self._ws()
        if self.s[self.i] in "\"'":
            k = self._scalar(":")
        else:
            j = self.s.find(":", self.i)
            if j < 0:
                raise ValueError(f"a {{...}} entry has no 'key: value' near: {self.s[self.i:self.i + 40]!r}")
            k = self.s[self.i:j].strip()
            self.i = j
        self._ws()
        if self.i < len(self.s) and self.s[self.i] == ":":
            self.i += 1
        return str(k)


_KEY_LINE = re.compile(r'^("(?:[^"\\]|\\.)*"|\'[^\']*\'|[^:]+?)\s*:(?:\s+(.*))?$')


class _Parser:
    def __init__(self, text: str):
        self.lines: list[tuple[int, str]] = []
        raw_lines = text.splitlines()
        self.raw = raw_lines
        for ln in raw_lines:
            if ln.strip() in ("---", "..."):
                continue
            c = _strip_comment(ln)
            if c.strip():
                self.lines.append((len(c) - len(c.lstrip(" ")), c.strip()))
        self.i = 0

    def parse(self) -> Any:
        if not self.lines:
            return None
        return self._block(self.lines[0][0])

    def _block(self, ind: int) -> Any:
        if self.i < len(self.lines) and self.lines[self.i][1].startswith("- ") or (
                self.i < len(self.lines) and self.lines[self.i][1] == "-"):
            return self._list(ind)
        if self.i < len(self.lines) and not _KEY_LINE.match(self.lines[self.i][1]):
            # a plain multi-line scalar (text that is not "key: value")
            parts = []
            while self.i < len(self.lines) and self.lines[self.i][0] >= ind:
                parts.append(self.lines[self.i][1])
                self.i += 1
            return _convert(" ".join(parts))
        return self._map(ind)

    def _list(self, ind: int) -> list:
        out = []
        while self.i < len(self.lines):
            li, text = self.lines[self.i]
            if li != ind or not (text.startswith("- ") or text == "-"):
                break
            rest = text[2:].strip() if text != "-" else ""
            self.i += 1
            if not rest:
                out.append(self._block(self.lines[self.i][0]) if self.i < len(self.lines) and self.lines[self.i][0] > ind else None)
            elif re.match(r"^[^\"'\[{][^:]*:(\s|$)", rest) or re.match(r"^\"[^\"]*\":(\s|$)", rest):
                # map item: first key on the dash line, more keys indented under it
                sub_ind = ind + 2
                self.lines.insert(self.i, (sub_ind, rest))
                out.append(self._map(sub_ind))
            else:
                out.append(_convert(rest))
        return out

    def _map(self, ind: int) -> dict:
        out: dict = {}
        while self.i < len(self.lines):
            li, text = self.lines[self.i]
            if li < ind:
                break
            if li > ind:
                self.i += 1  # stray deeper line; skip safely
                continue
            if text.startswith("- "):
                break
            m = re.match(r'^("(?:[^"\\]|\\.)*"|\'[^\']*\'|[^:]+?)\s*:(?:\s+(.*))?$', text)
            if not m:
                self.i += 1
                continue
            key = _convert(m.group(1)) if m.group(1)[0] in "\"'" else m.group(1).strip()
            val = (m.group(2) or "").strip()
            self.i += 1
            if val in ("|", ">", "|-", ">-", "|+", ">+"):
                out[str(key)] = self._block_text(ind, val[0] == ">")
            elif val:
                out[str(key)] = _convert(val)
            elif self.i < len(self.lines) and (self.lines[self.i][0] > ind or (
                    self.lines[self.i][0] == ind and self.lines[self.i][1].startswith("- "))):
                out[str(key)] = self._block(self.lines[self.i][0])
            else:
                out[str(key)] = None
        return out

    def _block_text(self, ind: int, fold: bool) -> str:
        parts = []
        while self.i < len(self.lines) and self.lines[self.i][0] > ind:
            parts.append(self.lines[self.i][1])
            self.i += 1
        return (" " if fold else "\n").join(parts)
