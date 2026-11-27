import httpx

from pokemanager.catalog.tcgdex import fetch_set
from pokemanager.models import CatalogCard

SET_FIXTURE = {
    "id": "sv03.5",
    "name": "151",
    "cardCount": {"official": 165, "total": 207},
    "cards": [
        {"id": "sv03.5-199", "localId": "199", "name": "Charizard ex", "image": "https://assets.tcgdex.net/en/sv/sv03.5/199"},
        {"id": "sv03.5-025", "localId": "025", "name": "Pikachu"},
    ],
}


def client_for(payload):
    def handler(request: httpx.Request):
        assert request.url == "https://api.tcgdex.net/v2/en/sets/sv03.5"
        return httpx.Response(200, json=payload)

    return httpx.Client(transport=httpx.MockTransport(handler))


def test_fetch_set_maps_fields():
    cards = fetch_set("sv03.5", client_for(SET_FIXTURE))
    assert cards[0] == CatalogCard("sv03.5-199", "Charizard ex", "sv03.5", "151", "199", 165,
                                   "https://assets.tcgdex.net/en/sv/sv03.5/199/high.png")


def test_fetch_set_strips_leading_zeros_and_missing_image():
    cards = fetch_set("sv03.5", client_for(SET_FIXTURE))
    assert cards[1].card_id == "sv03.5-025" and cards[1].local_id == "25" and cards[1].image_url is None
