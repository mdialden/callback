from pathlib import Path

import pytest
import yaml

from callback import yamlite

ROOT = Path(__file__).resolve().parents[2]
FILES = sorted([*ROOT.glob("templates/*.yaml"), *ROOT.glob("examples/*/*.yaml"), *ROOT.glob("packs/**/*.yaml")])


@pytest.mark.parametrize("path", FILES, ids=lambda p: str(p.relative_to(ROOT)))
def test_lite_matches_pyyaml(path):
    text = path.read_text()
    assert yamlite.loads(text, force_lite=True) == yaml.safe_load(text)


def test_round_trip():
    d = {"a": [1, "x: y", {"b": None}], "on": "on", "n": "ON", "e": [], "m": {}}
    assert yamlite.loads(yamlite.dump(d), force_lite=True) == d


def test_plain_multiline_scalar_and_errors(tmp_path):
    t = "consents:\n  rule:never pre-answered; legal boxes are left\n  for the person\nnext: 1\n"
    assert yamlite.loads(t, force_lite=True) == yaml.safe_load(t)
    p = tmp_path / "bad.yaml"
    p.write_text("a: {b, c}\n")
    import builtins
    if yamlite._yaml is None:
        with pytest.raises(ValueError, match="bad.yaml"):
            yamlite.load_file(p)
    assert yamlite.loads("a: {b: 1}\n", force_lite=True) == {"a": {"b": 1}}


def test_lite_error_names_file(tmp_path, monkeypatch):
    monkeypatch.setattr(yamlite, "_yaml", None)
    p = tmp_path / "facts.yaml"
    p.write_text("a: {oops}\n")
    with pytest.raises(ValueError, match="facts.yaml is not valid YAML"):
        yamlite.load_file(p)
