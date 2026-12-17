from callback.sources import families as F

PACK = {"exclude_titles": ["engineer"],
        "title_families": [{"name": "apprentice", "titles": ["apprentice", "trades helper"]},
                           {"name": "maintenance", "titles": ["maintenance technician", "building maintenance", "maintenance engineer"]},
                           {"name": "lead", "titles": ["foreman", "site supervisor"]}]}


def test_split_words_from_plain_speech():
    assert F.split_words("warehouse or forklift work, ideally days") == ["warehouse", "forklift"]
    assert F.split_words(["Care aide / home support", "PSW"]) == ["care aide", "home support", "psw"]


def test_variants_spelling_and_synonyms():
    v = F.variants("Senior Construction Labourer")
    assert v[:2] == ["senior construction labourer", "construction labourer"] and "construction laborer" in v
    v = F.variants("care aide")
    assert "care assistant" in v and "personal support worker" in v


def test_families_tiers_and_excludes():
    fams = F.families_from_words("electrical apprentice, maintenance", PACK)
    by = {f["name"]: f for f in fams}
    assert by["electrical apprentice"]["tier"] == "core" and by["electrical apprentice"]["from"] == "you"
    assert by["apprentice"]["tier"] == "near"
    assert by["maintenance"]["tier"] == "near" and "maintenance engineer" not in by["maintenance"]["titles"]
    assert by["lead"]["tier"] == "wide"
    assert all("engineer" in f["exclude"] for f in fams)


def test_family_of_and_yields():
    fams = F.families_from_words("line cook", {})
    assert F.family_of("Line Cook - Evenings", fams) == "line cook"
    assert F.family_of("Prep Cook", fams) == "line cook"  # synonym variant
    assert F.family_of("Accountant", fams) is None
    rows = F.attribute([{"title": "Line Cook"}, {"title": "Driver"}], fams)
    assert rows[0]["family"] == "line cook" and rows[1]["family"] is None
    assert F.yields(rows, fams)[0] == {"family": "line cook", "tier": "core", "from": "you", "kept": 1, "titles": len(fams[0]["titles"])}


def test_broaden_stops_when_enough_and_reports_thin():
    fams = F.families_from_words("electrical apprentice", PACK)
    seen_tiers = []

    def run(cfg):
        tier = cfg["families"][0]["tier"]
        seen_tiers.append(tier)
        found = {"core": [{"title": "Electrical Apprentice", "url": "1", "company": "A"}],
                 "near": [{"title": "Trades Helper", "url": "2", "company": "B"},
                          {"title": "Electrical Apprentice", "url": "1", "company": "A"}],
                 "wide": [{"title": "Foreman", "url": "3", "company": "C"}]}[tier]
        return [dict(r) for r in found], {"src": {"kept": len(found)}}
    rows, info = F.broaden({"families": fams}, run, min_kept=2)
    assert seen_tiers == ["core", "near"] and info["tiers_run"] == ["core", "near"] and not info["thin"]
    assert len(rows) == 2 and rows[1]["family"] == "apprentice" and rows[1]["family_tier"] == "near"
    y = {d["family"]: d["kept"] for d in info["yields"]}
    assert y["electrical apprentice"] == 1 and y["apprentice"] == 1 and y["lead"] == 0
    seen_tiers.clear()
    rows, info = F.broaden({"families": fams}, run, min_kept=10, tiers=("core",))
    assert seen_tiers == ["core"] and info["thin"]


def test_load_real_pack():
    pack = F.load_pack("trades")
    assert pack.get("id") == "trades" and pack.get("title_families")
    assert F.load_pack("no-such-pack") == {}
    fams = F.families_from_words("journeyman electrician", pack)
    assert any(f["from"] == "pack" for f in fams)


def test_yield_table():
    t = F.yield_table({"yields": [{"family": "cook", "tier": "core", "from": "you", "kept": 3}], "thin": True,
                       "kept": 3, "tiers_run": ["core", "near"]})
    assert "| cook | core | your words | 3 |" in t and "Thin market: 3 roles" in t
