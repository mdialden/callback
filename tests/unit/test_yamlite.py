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
