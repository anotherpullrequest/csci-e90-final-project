from pokemanager.models import CardPrices, CatalogCard, InventoryItem
from pokemanager.web.collection_view import collection_view, collector_sort_key, filter_options

ME, SV = ("me", "Mega Evolution"), ("sv", "Scarlet & Violet")


def card(set_id, set_name, local, series, release, n=None):
    return CatalogCard(f"{set_id}-{local}", f"{set_name} {local}", set_id, set_name, local, 100, None,
                       series[0] if series else None, series[1] if series else None, release)


CARDS = ([card("30th", "30th Celebration", str(i), ME, "2026-09-16") for i in range(1, 6)]
         + [card("me06", "Delta Reign", str(i), ME, "2026-11-06") for i in range(1, 4)]
         + [card("sv03.5", "151", loc, SV, "2023-09-22") for loc in ("1", "2", "10", "TG01")]
         + [card("old", "Old Set", "1", None, None)])


def item(card_id, n=0):
    return InventoryItem("u", f"i-{card_id}-{n}", card_id, None, None, "2026-11-01T12:00:00Z")


def view(items, **kw):
    args = {"set_id": None, "series_id": None, "missing": False, **kw}
    return collection_view(items, CARDS, {"sv03.5-10": CardPrices("sv03.5-10", 500, {})}, **args)


def tiles(set_group):
    return [(t["card"].local_id, t["missing"]) for t in set_group["tiles"]]


def test_collector_sort_key_orders_numbers_then_text():
    ids = ["10", "2", "TG01", "001", "199a", "SV-P 001"]
    assert sorted(ids, key=collector_sort_key) == ["001", "2", "10", "199a", "SV-P 001", "TG01"]


def test_filter_options_newest_series_and_sets_first():
    opts = filter_options(CARDS, [item("me06-1")])
    assert [o["series_id"] for o in opts] == ["me", "sv", "other"]
    assert [s["set_id"] for s in opts[0]["sets"]] == ["me06", "30th"]
    assert opts[0]["sets"][0]["owned"] == 1 and opts[0]["sets"][0]["total"] == 3
    assert opts[2]["series_name"] == "Other sets"


def test_all_groups_owned_cards_by_series_then_set():
    v = view([item("30th-2"), item("me06-1"), item("sv03.5-10")])
    assert [g["series_id"] for g in v["groups"]] == ["me", "sv"]
    assert [s["set_id"] for s in v["groups"][0]["sets"]] == ["me06", "30th"]
    s151 = v["groups"][1]["sets"][0]
    assert tiles(s151) == [("10", False)] and s151["owned"] == 1 and s151["total"] == 4 and s151["pct"] == 25
    assert s151["tiles"][0]["raw_cents"] == 500


def test_duplicates_show_twice():
    v = view([item("sv03.5-10", 1), item("sv03.5-10", 2)])
    s = v["groups"][0]["sets"][0]
    assert len(s["tiles"]) == 2 and s["owned"] == 1


def test_series_filter_limits_groups():
    v = view([item("30th-2"), item("sv03.5-10")], series_id="sv")
    assert v["selected_series"] == "sv" and [g["series_id"] for g in v["groups"]] == ["sv"]


def test_single_set_with_missing_fills_in_number_order():
    v = view([item("sv03.5-10"), item("30th-1")], set_id="sv03.5", missing=True)
    assert v["show_missing"] and v["selected_set"] == "sv03.5"
    assert [g["series_id"] for g in v["groups"]] == ["sv"]
    assert tiles(v["groups"][0]["sets"][0]) == [("1", True), ("2", True), ("10", False), ("TG01", True)]


def test_single_set_without_missing_shows_owned_only():
    v = view([item("sv03.5-10")], set_id="sv03.5")
    assert tiles(v["groups"][0]["sets"][0]) == [("10", False)] and not v["show_missing"]


def test_missing_ignored_without_single_set():
    v = view([item("sv03.5-10")], missing=True)
    assert not v["show_missing"]
    assert all(not t["missing"] for g in v["groups"] for s in g["sets"] for t in s["tiles"])


def test_unknown_filter_falls_back_to_all():
    v = view([item("30th-2"), item("sv03.5-10")], set_id="bogus", series_id="xy")
    assert v["selected_set"] is None and v["selected_series"] is None
    assert [g["series_id"] for g in v["groups"]] == ["me", "sv"]


def test_cards_without_series_group_as_other():
    v = view([item("old-1"), item("sv03.5-10")])
    assert v["groups"][-1]["series_name"] == "Other sets"


def test_item_for_card_missing_from_catalog_still_shows():
    v = view([item("gone-1")])
    t = v["groups"][-1]["sets"][-1]["tiles"][0]
    assert t["card"] is None and t["item"].card_id == "gone-1"


def test_empty_collection_has_no_groups():
    assert view([])["groups"] == []


def _rarity_cards():
    from dataclasses import replace
    rarities = {"1": "Common", "2": "Special illustration rare", "3": "Double rare"}
    return [replace(card("sv03.5", "151", n, SV, "2023-09-22"), rarity=r) for n, r in rarities.items()]


def test_sort_by_value_puts_most_valuable_first_and_unpriced_last():
    cards = _rarity_cards()
    prices = {"sv03.5-1": CardPrices("sv03.5-1", 500, {}), "sv03.5-3": CardPrices("sv03.5-3", 9000, {})}
    v = collection_view([item("sv03.5-1"), item("sv03.5-2"), item("sv03.5-3")], cards, prices, None, None, False,
                        sort="value")
    assert [t["card"].local_id for t in v["groups"][0]["sets"][0]["tiles"]] == ["3", "1", "2"]
    assert v["sort"] == "value"


def test_sort_by_rarity_rarest_first_then_number():
    cards = _rarity_cards()
    v = collection_view([item("sv03.5-1"), item("sv03.5-2"), item("sv03.5-3")], cards, {}, None, None, False,
                        sort="rarity")
    assert [t["card"].local_id for t in v["groups"][0]["sets"][0]["tiles"]] == ["2", "3", "1"]


def test_sort_by_rarity_missing_tiles_stay_last_and_unknown_sort_is_number():
    cards = _rarity_cards()
    v = collection_view([item("sv03.5-3")], cards, {}, "sv03.5", None, True, sort="rarity")
    assert tiles(v["groups"][0]["sets"][0]) == [("3", False), ("2", True), ("1", True)]
    v = collection_view([item("sv03.5-3"), item("sv03.5-1")], cards, {}, None, None, False, sort="bogus")
    assert [t["card"].local_id for t in v["groups"][0]["sets"][0]["tiles"]] == ["1", "3"] and v["sort"] == "number"


def test_rarity_rank_orders_known_tiers_and_unknown_last():
    from pokemanager.web.collection_view import rarity_rank
    assert rarity_rank("Special illustration rare") > rarity_rank("Double rare") > rarity_rank("Common")
    assert rarity_rank("Hyper rare") > rarity_rank("Ultra Rare") > rarity_rank("Rare")
    assert rarity_rank(None) < rarity_rank("Common") and rarity_rank("Something new") < rarity_rank("Common")


def test_scope_items_by_set_series_other_and_unknown():
    from pokemanager.models import CatalogCard, InventoryItem
    from pokemanager.web.collection_view import scope_items
    cards = {"A": CatalogCard("A", "Charizard ex", "sv03.5", "151", "199", 165, None, "sv", "Scarlet & Violet"),
             "B": CatalogCard("B", "Pikachu", "sv08", "Surging Sparks", "57", 191, None, "sv", "Scarlet & Violet"),
             "C": CatalogCard("C", "Mew", "30th", "30th Celebration", "1", 50, None)}
    items = [InventoryItem("u", i, c, None, None, "2026-11-01T00:00:00Z") for i, c in
             (("i1", "A"), ("i2", "B"), ("i3", "C"), ("i4", "gone"))]
    assert scope_items(items, cards, "set:sv03.5") == ([items[0]], "151 only")
    assert scope_items(items, cards, "series:sv") == (items[:2], "Scarlet & Violet series only")
    assert scope_items(items, cards, "series:other") == ([items[2]], "Other sets series only")
    assert scope_items(items, cards, "set:nope") == (items, None)
    assert scope_items(items, cards, "") == (items, None)
