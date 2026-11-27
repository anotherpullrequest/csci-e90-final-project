from pokemanager.catalog.match import match_card, parse_collector_number
from pokemanager.models import CatalogCard, IdentifyResult


def card(card_id, name, set_id, set_name, local_id, count):
    return CatalogCard(card_id, name, set_id, set_name, local_id, count, None)


class Index:
    def __init__(self, cards):
        self.cards = cards

    def by_local_id(self, local_id):
        return [c for c in self.cards if c.local_id == local_id]

    def all_cards(self):
        return list(self.cards)


index = Index([
    card("sv03.5-199", "Charizard ex", "sv03.5", "151", "199", 165),
    card("sv04-199", "Other Card", "sv04", "Paradox Rift", "199", 182),
    card("sv03.5-25", "Pikachu", "sv03.5", "151", "25", 165),
    card("sv03.5-6", "Charizard ex", "sv03.5", "151", "6", 165),
    card("sv01-1", "Pineco", "sv01", "Scarlet & Violet", "1", 198),
])


def test_parse_collector_number():
    assert parse_collector_number("025/165") == ("25", 165)
    assert parse_collector_number("SWSH050") == ("SWSH050", None)
    assert parse_collector_number(" 199 / 165 ") == ("199", 165)
    assert parse_collector_number("") is None


def test_match_prefers_set_count_and_name():
    r = match_card(IdentifyResult("Charizard ex", "151", "199/165", "full art", 0.9), index)
    assert r.best.card_id == "sv03.5-199"
    assert [c.card_id for c in r.alternatives] == ["sv04-199"]


def test_match_leading_zeros():
    r = match_card(IdentifyResult("Pikachu", "151", "025/165", "regular", 0.9), index)
    assert r.best.card_id == "sv03.5-25"


def test_match_no_number_uses_name():
    r = match_card(IdentifyResult("Pikachu", "151", "", "regular", 0.9), index)
    assert r.best.card_id == "sv03.5-25"
    weak = match_card(IdentifyResult("Pikach", "151", "", "regular", 0.9), Index([card("x-1", "Pichu", "x", "X", "1", 10)]))
    assert weak.best is None


def test_match_unknown_card_returns_no_best():
    r = match_card(IdentifyResult("Not A Card", "?", "999/999", "", 0.2), index)
    assert r.best is None and len(r.alternatives) <= 3


def test_match_number_not_in_catalog_but_no_candidates():
    r = match_card(IdentifyResult("Not A Card", "?", "", "", 0.2), index)
    assert r.best is None and len(r.alternatives) == 3
