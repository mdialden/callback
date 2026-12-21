#!/usr/bin/env python3
"""Repo checks for Callback (stdlib only). Run from anywhere: uv run --with pytest --with pyyaml python tests/check.py

1. Every playbook has the required sections.
2. Every command in COMMANDS.md has an entry in every harness adapter.
3. Chat instruction files fit their size limits.
4. templates/resume.html and the example resume pass the ATS structure check.
5. Examples are marked synthetic; emails in the repo use example domains.
6. Onboarding v2 (CORE.md + blocks/): core size limit, state-pack template, pinned consent
   and skip rules, no example markers in question lines, capability card and permission
   table present, ONBOARDING.md regenerated, COPY-PASTE says sign in first.
7. Personal-data scan: no protected term appears anywhere in the repo.
   Terms are stored only as SHA-256 hashes of their normalized tokens, so the
   repo never contains them. Extra terms: tests/denylist.local.txt (gitignored),
   one per line, or the CALLBACK_DENYLIST env var (comma-separated).
8. Engine wiring: playbooks name the CLI with a by-hand fallback, blocks and CORE.md save to every me/ file
   the engine reads, COMMANDS.md engine commands exist, every CLI command answers --help, templates pass ATS.
9. What people read names the installed command: no "python3 ..." or "pip install" (Windows has neither), and the
   start hook is one harmless line with no permission rules.
"""
from __future__ import annotations

import hashlib
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SECTIONS = ["Goal", "Inputs", "Steps", "Outputs", "Minimal vs Full", "Rules that apply"]
HASHED_TERMS = {  # sha256(normalized term)[:20] -> token count
    "2e0af263c88c69ecc23a": 1, "53f1f5117ea1c3bd4f4b": 1, "7c59e3e53863858d183c": 1,
    "f6d36a014eb6d4eb7214": 1, "173d015dd7053247a74e": 1, "8cc51426c59102ad4cab": 1,
    "5fcf9c99c9b561be0e3e": 1, "66e5e667bf7114803370": 3, "fe9b1d6bf5aaef8718af": 2,
    "e0aa81dd500c530a70b5": 1, "04e5843c4f1702c5057f": 1, "bf073c7eec9e8f0ae76a": 1,
    "ee9787e6568e270f688c": 1,
}
SKIP_DIRS = {".git", "data", "__pycache__", ".claude", ".engine", ".pytest_cache", "me"}
SKIP_FILES = {"denylist.local.txt"}
ALLOWED_EMAIL_DOMAINS = {"example.com", "example.org", "anthropic.com"}

failures: list[str] = []


def fail(msg: str) -> None:
    failures.append(msg)


def norm_tokens(text: str) -> list[str]:
    return [t for t in re.split(r"[^a-z0-9]+", text.lower()) if t]


def h(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()[:20]


def repo_files():
    for p in ROOT.rglob("*"):
        if p.is_file() and not (set(p.relative_to(ROOT).parts) & SKIP_DIRS) and p.name not in SKIP_FILES:
            yield p


def check_playbooks() -> int:
    n = 0
    for p in sorted((ROOT / "playbooks").glob("*.md")):
        n += 1
        text = p.read_text()
        heads = re.findall(r"^## (.+?)\s*$", text, re.M)
        for s in SECTIONS:
            if s not in heads:
                fail(f"playbook {p.name}: missing section '## {s}'")
        if "guidance level" not in text:
            fail(f"playbook {p.name}: does not reference the guidance level")
    if n < 21:
        fail(f"expected 21 playbooks, found {n}")
    return n


def load_commands() -> list[tuple[str, str]]:
    rows = []
    for line in (ROOT / "COMMANDS.md").read_text().splitlines():
        m = re.match(r"^\| (/[a-z]+) \| ([^|]+) \| [^|]+ \| L\d \| L\d \|$", line.strip())
        if m:
            rows.append((m.group(1), m.group(2).strip()))
    return rows


def check_commands() -> int:
    cmds = load_commands()
    if len(cmds) < 24:
        fail(f"expected 24 commands, found {len(cmds)}")
    cc = ROOT / "adapters" / "claude-code" / ".claude"
    texts = {
        "chatgpt": (ROOT / "adapters/chatgpt/INSTRUCTIONS.md").read_text(),
        "gemini": (ROOT / "adapters/gemini/GEM-INSTRUCTIONS.md").read_text(),
        "claude-ai": (ROOT / "adapters/claude-ai/PROJECT-INSTRUCTIONS.md").read_text(),
        "plain-chat": (ROOT / "adapters/plain-chat/COPY-PASTE.md").read_text(),
        "other": (ROOT / "adapters/other/AGENTS.md").read_text(),
        "onboarding": (ROOT / "ONBOARDING.md").read_text(),
    }
    for cmd, playbook in cmds:
        name = cmd[1:]
        if not (cc / "skills" / f"callback-{name}" / "SKILL.md").is_file():
            fail(f"claude-code: no skill for {cmd}")
        if not (cc / "commands" / f"{name}.md").is_file():
            fail(f"claude-code: no command file for {cmd}")
        for harness, t in texts.items():
            if not re.search(re.escape(cmd) + r"\b", t):
                fail(f"{harness}: command {cmd} missing")
        if not (ROOT / playbook).is_file():
            fail(f"{cmd}: playbook {playbook} not found")
    return len(cmds)


def check_sizes() -> None:
    for rel, limit in [("adapters/chatgpt/INSTRUCTIONS.md", 8000), ("adapters/gemini/GEM-INSTRUCTIONS.md", 8000),
                       ("adapters/claude-ai/PROJECT-INSTRUCTIONS.md", 8000)]:
        n = len((ROOT / rel).read_text())
        if n > limit:
            fail(f"{rel}: {n} chars, over {limit}")


def check_ats() -> None:
    py = sys.executable
    for rel, extra in [("templates/resume.html", ["--template"]), ("examples/demo-persona-lab/resume.html", [])]:
        r = subprocess.run([py, str(ROOT / "scripts/ats_check.py"), str(ROOT / rel), *extra], capture_output=True, text=True)
        if r.returncode != 0:
            fail(f"ATS check failed for {rel}: {r.stdout.strip()}")
    # every resume template x every demo persona, rendered, must pass (95+)
    r = subprocess.run([py, str(ROOT / "scripts/ats_check.py"), "--templates"], capture_output=True, text=True)
    if r.returncode != 0:
        fail(f"ATS template self-check failed: {(r.stdout + r.stderr).strip()[-600:]}")


def check_examples_and_emails() -> None:
    for p in (ROOT / "examples").rglob("*"):
        if p.is_file() and p.name != "README.md" and "SYNTHETIC" not in p.read_text():
            fail(f"example not marked SYNTHETIC: {p.relative_to(ROOT)}")
    for p in repo_files():
        try:
            text = p.read_text()
        except UnicodeDecodeError:
            continue
        for dom in re.findall(r"[A-Za-z0-9._%+-]+@([A-Za-z0-9.-]+\.[A-Za-z]{2,})", text):
            if dom.lower() not in ALLOWED_EMAIL_DOMAINS:
                fail(f"non-example email domain '{dom}' in {p.relative_to(ROOT)}")


def check_personal_data() -> int:
    terms = dict(HASHED_TERMS)
    extra = []
    local = ROOT / "tests" / "denylist.local.txt"
    if local.is_file():
        extra += [t for t in local.read_text().splitlines() if t.strip()]
    extra += [t for t in os.environ.get("CALLBACK_DENYLIST", "").split(",") if t.strip()]
    for t in extra:
        toks = norm_tokens(t)
        if toks:
            terms[h(" ".join(toks))] = len(toks)
    sizes = sorted(set(terms.values()))
    scanned = 0
    for p in repo_files():
        try:
            text = p.read_text()
        except UnicodeDecodeError:
            continue
        scanned += 1
        toks = norm_tokens(text)
        for n in sizes:
            for i in range(len(toks) - n + 1):
                if h(" ".join(toks[i:i + n])) in terms:
                    fail(f"personal-data term found in {p.relative_to(ROOT)} near token {i}")
                    break
        for name_part in [p.name, str(p.relative_to(ROOT))]:
            for tok in norm_tokens(name_part):
                if h(tok) in terms:
                    fail(f"personal-data term in path {p.relative_to(ROOT)}")
    return scanned


CORE_LIMIT = 7500
EXAMPLE_MARKERS = re.compile(r"\b(for example|for instance|e\.g\.|such as|like)\b", re.I)


def check_onboarding_v2() -> None:
    core = (ROOT / "CORE.md").read_text()
    if len(core) > CORE_LIMIT:
        fail(f"CORE.md: {len(core)} chars, over {CORE_LIMIT}")
    for fence in ["```record.md", "```answers.yaml", "```policy.yaml", "```next.txt"]:
        if fence not in core:
            fail(f"CORE.md: state pack template missing {fence}")
    for key in ["guidance_level", "needs_you", "consents: left_to_person", "permissions:", "password_manager:", "deal_breakers"]:
        if key not in core:
            fail(f"CORE.md: state pack schema missing '{key}'")
    must = {
        "consent rule pinned": r"Consents are theirs.*even if they ask.*Refuse",
        "skip rule pinned": r"Skip is not a filter",
        "no assumed location": r"Never assume location",
        "no saved without pack": r"No \"saved\" without proof",
        "scripts word for word": r"Scripts word for word",
        "pinned rules travel in pack": r"Pinned: .*consents are theirs.*skip is not a filter",
        "tailor claims table": r"claims table",
        "tailor ATS gate": r"ATS gate",
        "step by step one question": r"Step by step \| ONE question per message",
    }
    for name, rx in must.items():
        if not re.search(rx, core, re.S):
            fail(f"CORE.md: missing {name}")
    blocks = sorted((ROOT / "blocks").glob("*.md"))
    if len(blocks) < 13:
        fail(f"blocks/: expected 13+ block files, found {len(blocks)}")
    for b in blocks:
        for i, line in enumerate(b.read_text().splitlines(), 1):
            if line.lstrip().startswith("- ") and "?" in line and EXAMPLE_MARKERS.search(line):
                fail(f"{b.name}:{i}: example marker in a question line: {line.strip()[:80]}")
    allb = "\n".join(b.read_text() for b in blocks)
    for label in ["Tool:", "Can do now:", "Permission:", "Recommended:"]:
        if label not in (ROOT / "blocks/00b-capability-card.md").read_text():
            fail(f"capability card: header line '{label}' missing")
    if "How to take it back" not in allb or "Risk" not in allb:
        fail("Block 8: permission table needs Risk and How to take it back columns")
    if "a statement, not a question" not in allb:
        fail("Block 5m: consents must be a statement")
    if "password manager" not in (ROOT / "blocks/09-secrets.md").read_text().lower():
        fail("Block 9: must ask about a password manager")
    sys.path.insert(0, str(ROOT / "scripts"))
    import build_adapters  # noqa: E402
    if (ROOT / "ONBOARDING.md").read_text() != build_adapters.build_onboarding():
        fail("ONBOARDING.md is stale: run uv run python scripts/build_adapters.py")
    for rel in ["adapters/chatgpt/INSTRUCTIONS.md", "adapters/gemini/GEM-INSTRUCTIONS.md", "adapters/claude-ai/PROJECT-INSTRUCTIONS.md"]:
        if "Pinned rules" not in (ROOT / rel).read_text():
            fail(f"{rel}: does not carry the core pinned rules")
    cp = (ROOT / "adapters/plain-chat/COPY-PASTE.md").read_text()
    if "Sign in first" not in cp or "Continue in a new chat" not in cp:
        fail("COPY-PASTE.md: must say sign in first and how to continue with a state pack")


def check_file_first() -> None:
    import filecmp
    import shutil
    import tempfile
    gi = (ROOT / ".gitignore").read_text().splitlines()
    if "me/" not in gi:
        fail(".gitignore: me/ must be ignored")
    if any(l.strip() in ("/.claude/", ".claude/") for l in gi):
        fail(".gitignore: .claude/ must be committed (only settings.local.json ignored)")
    boot = {n: (ROOT / n).read_text() if (ROOT / n).is_file() else "" for n in ["CLAUDE.md", "AGENTS.md", "GEMINI.md"]}
    for n, t in boot.items():
        for must in ["CORE.md", "callback next --json", "install.sh", "install.ps1", "Lite mode", "Only `callback next` decides", "Read-only here", "Never commit"]:
            if must not in t:
                fail(f"{n}: bootstrap missing '{must}'")
    if len(set(boot.values())) != 1:
        fail("CLAUDE.md, AGENTS.md and GEMINI.md must be the same bootstrap (run build_adapters.py)")
    src, dst = ROOT / "adapters/claude-code/.claude", ROOT / ".claude"
    for f in src.rglob("*.md"):
        g = dst / f.relative_to(src)
        if not g.is_file() or not filecmp.cmp(f, g, shallow=False):
            fail(f"root .claude/ out of sync: {f.relative_to(src)}")
    for f in (dst / "skills").glob("*/SKILL.md"):
        t = f.read_text()
        if "me/answers.yaml" not in t or "Re-read" not in t:
            fail(f"{f.parent.name}: skill must re-read me/ files first")
    tl = (dst / "skills/callback-tailor/SKILL.md").read_text()
    if "callback ats" not in tl or "claims.md" not in tl:
        fail("callback-tailor: must write me/packs/<id>/ claims.md and run callback ats")
    with tempfile.TemporaryDirectory() as tmp:
        t = Path(tmp)
        shutil.copytree(ROOT / "scripts", t / "scripts")
        shutil.copytree(ROOT / "templates", t / "templates")
        r = subprocess.run([sys.executable, str(t / "scripts/init_me.py")], capture_output=True, text=True)
        need = ["record.md", "answers.yaml", "policy.yaml", "search.yaml", "facts.yaml", "tracker.csv", "progress.md", "log.md", "packs", "runs"]
        missing = [n for n in need if not (t / "me" / n).exists()]
        if r.returncode != 0 or missing:
            fail(f"init_me.py: failed or missing {missing}: {r.stderr.strip()[:200]}")
        (t / "me/record.md").write_text("kept")
        subprocess.run([sys.executable, str(t / "scripts/init_me.py")], capture_output=True, text=True)
        if (t / "me/record.md").read_text() != "kept":
            fail("init_me.py: overwrote an existing file")


ME_FILES = ["me/record.md", "me/answers.yaml", "me/policy.yaml", "me/search.yaml", "me/facts.yaml"]


def check_engine_wiring() -> None:
    """Playbooks call the real CLI (with a by-hand fallback); onboarding writes the files the engine reads;
    every engine command in COMMANDS.md exists in callback/cli.py."""
    sys.path.insert(0, str(ROOT))
    from callback import cli  # noqa: E402
    for p in sorted((ROOT / "playbooks").glob("*.md")):
        t = p.read_text()
        if "**Engine.**" not in t or "by hand" not in t:
            fail(f"playbook {p.name}: needs an **Engine.** line naming the CLI and the by-hand fallback")
    blocks = "\n".join(b.read_text() for b in sorted((ROOT / "blocks").glob("*.md")))
    for f in ME_FILES:
        if f"`{f}`" not in blocks:
            fail(f"blocks/: no block says it saves to {f}")
    core = (ROOT / "CORE.md").read_text()
    for f in ME_FILES:
        if f"`{f}`" not in core:
            fail(f"CORE.md: saving does not name {f}")
    cmds_md = (ROOT / "COMMANDS.md").read_text()
    for name in re.findall(r"`([a-z]+)[ `\[]", cmds_md.split("## Engine commands", 1)[-1].split("## Talking style")[0]):
        if name not in cli.COMMANDS and name != "callback":
            fail(f"COMMANDS.md: engine command '{name}' is not in callback/cli.py")
    for name in cli.COMMANDS:
        r = subprocess.run([sys.executable, "-m", "callback", name, "--help"], cwd=ROOT, capture_output=True, text=True)
        if r.returncode != 0:
            fail(f"python -m callback {name} --help failed: {r.stderr[-200:]}")


OLD_COMMANDS = re.compile(r"(?<!uv run )python3? (-m callback|scripts/)|\bpip3? install\b")
SEARCH_BRANCH = {"playbooks/02-search.md", "playbooks/03-score.md"}  # being rewritten on their own branch; remove once merged


def check_one_command() -> None:
    import json
    docs = [ROOT / n for n in ["README.md", "CORE.md", "COMMANDS.md", "RULES.md", "CLAUDE.md", "ONBOARDING.md"]]
    for d in ["blocks", "playbooks", "adapters", "examples", "templates", ".claude"]:
        docs += list((ROOT / d).rglob("*.md"))
    for p in docs:
        rel = p.relative_to(ROOT).as_posix()
        m = OLD_COMMANDS.search(p.read_text())
        if m and rel not in SEARCH_BRANCH:
            fail(f"{rel}: says '{m.group(0)}'; use the callback command, which works on every system")
    for f in (ROOT / ".claude/settings.json", ROOT / "adapters/claude-code/.claude/settings.json"):
        got = json.loads(f.read_text()) if f.is_file() else {}
        if set(got) != {"hooks"} or "session-start.cmd" not in json.dumps(got):
            fail(f"{f.relative_to(ROOT)}: must hold the start hook and nothing else (no permission rules)")


def check_engine() -> int:
    """The package imports, every CLI command answers --help, and the unit tests pass when pytest is installed."""
    py = sys.executable
    r = subprocess.run([py, "-m", "callback", "--help"], cwd=ROOT, capture_output=True, text=True)
    if r.returncode != 0:
        fail(f"python -m callback --help failed: {r.stderr[-300:]}")
        return 0
    try:
        import pytest  # noqa: F401
    except ImportError:
        print("  (pytest not installed: unit tests skipped; pip install pytest pyyaml to run them)")
        return -1
    r = subprocess.run([py, "-m", "pytest", "-q", "tests/unit"], cwd=ROOT, capture_output=True, text=True)
    last = (r.stdout.strip().splitlines() or [""])[-1]
    if r.returncode != 0:
        fail(f"unit tests failed: {last}\n{r.stdout[-1500:]}")
    m = re.search(r"(\d+) passed", last)
    return int(m.group(1)) if m else 0


def main() -> int:
    n_pb = check_playbooks()
    n_cmd = check_commands()
    check_sizes()
    check_ats()
    check_examples_and_emails()
    check_onboarding_v2()
    check_file_first()
    check_engine_wiring()
    check_one_command()
    n_files = check_personal_data()
    n_unit = check_engine()
    if failures:
        print("FAIL")
        for f in failures:
            print(f"  - {f}")
        return 1
    print(f"PASS: {n_pb} playbooks with all sections, {n_cmd} commands in 7 harness surfaces, "
          f"instruction sizes ok, ATS gate and templates ok, engine wiring ok, onboarding v2 rules ok, file-first bootstrap ok, examples synthetic, personal-data scan clean over {n_files} files, "
          f"engine ok ({'unit tests skipped' if n_unit < 0 else str(n_unit) + ' unit tests passed'})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
