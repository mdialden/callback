from callback.sources import catalog


def test_us_remote_defaults():
    ch = catalog.channels_for(["USA"], ["remote", "onsite"], regions=["WA"])
    assert "usajobs" in ch["government_banks"] and "indeed" in ch["general_boards"]
    assert "himalayas" in ch["remote_boards"]
    assert ch["public_sector_portals"][0]["slug"] == "washington"


def test_uk_drops_nhs_outside_health():
    assert "nhsjobs" not in catalog.channels_for(["UK"], fields=["trades"])["government_banks"]
    assert "nhsjobs" in catalog.channels_for(["UK"], fields=["health"])["government_banks"]


def test_country_pack_sources_win():
    ch = catalog.channels_for(["CA"], country_packs={"CA": {"sources": {"government_banks": ["jobbank"]}}})
    assert ch["government_banks"] == ["jobbank"] and "general_boards" not in ch


def test_unknown_country_and_source_fit():
    ch = catalog.channels_for(["NG"])
    assert "jooble" in ch["general_boards"]
    assert catalog.source_fits("jobbank", "CA") and not catalog.source_fits("jobbank", "US")
    assert catalog.source_fits("remotive", "NG") and not catalog.source_fits("nope", None)


def test_by_hand_filters():
    items = catalog.by_hand(["CA"], fields=["trades"], regions=["BC"])
    names = [i["name"] for i in items]
    assert "SkilledTradesBC" in names and "Ontario Public Service" not in names
    assert "Make a Future (BC schools)" not in names  # education only
    assert any(i["group"] == "agencies" for i in items)
    assert all(i["url"].startswith("https://") for c in catalog.BY_HAND.values() for i in c)


def test_fields_for_packs():
    assert catalog.fields_for_packs(["care-aide", "trades", "unknown"]) == ["health", "trades"]
