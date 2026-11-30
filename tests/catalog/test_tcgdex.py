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


def test_fetch_set_maps_series_and_release():
    payload = {**SET_FIXTURE, "serie": {"id": "sv", "name": "Scarlet & Violet"}, "releaseDate": "2023-09-22"}
    c = fetch_set("sv03.5", client_for(payload))[0]
    assert (c.series_id, c.series_name, c.release_date) == ("sv", "Scarlet & Violet", "2023-09-22")


def test_fetch_set_without_series_is_none():
    c = fetch_set("sv03.5", client_for(SET_FIXTURE))[0]
    assert (c.series_id, c.series_name, c.release_date) == (None, None, None)


def test_fetch_series_set_ids():
    from pokemanager.catalog.tcgdex import fetch_series_set_ids

    def h(req):
        assert req.url == "https://api.tcgdex.net/v2/en/series/sv"
        return httpx.Response(200, json={"sets": [{"id": "sv01"}, {"id": "sv03.5"}]})
    assert fetch_series_set_ids("sv", httpx.Client(transport=httpx.MockTransport(h))) == ["sv01", "sv03.5"]
