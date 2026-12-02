import httpx
import pytest

from pokemanager.frontpage.shops import BOSTON, ShopsError, shops_near

OVERPASS = {"elements": [
    {"type": "node", "id": 1, "lat": 42.40, "lon": -71.06, "tags": {"name": "Far Comics", "shop": "comics"}},
    {"type": "node", "id": 2, "lat": 42.361, "lon": -71.059, "tags": {"shop": "games"}},
    {"type": "way", "id": 3, "center": {"lat": 42.362, "lon": -71.058},
     "tags": {"name": "Near Games", "shop": "games", "addr:street": "Main St", "addr:housenumber": "5"}},
]}


def client(status=200, body=None):
    return httpx.Client(transport=httpx.MockTransport(
        lambda req: httpx.Response(status, json=body if body is not None else OVERPASS)))


def test_shops_near_sorts_by_distance_and_skips_unnamed():
    out = shops_near(*BOSTON, client())
    assert [s["name"] for s in out] == ["Near Games", "Far Comics"]
    assert out[0]["distance_km"] < out[1]["distance_km"]
    assert out[0]["osm_url"] == "https://www.openstreetmap.org/way/3"
    assert out[0]["address"] == "5 Main St"


def test_shops_near_limit():
    many = {"elements": [{"type": "node", "id": i, "lat": 42.36, "lon": -71.06, "tags": {"name": f"S{i}"}}
                         for i in range(20)]}
    assert len(shops_near(*BOSTON, client(body=many))) == 8


def test_shops_near_error_raises():
    with pytest.raises(ShopsError):
        shops_near(*BOSTON, client(status=504, body={}))


def test_shops_near_falls_back_to_mirror():
    hosts = []

    def handler(req):
        hosts.append(req.url.host)
        return httpx.Response(504) if req.url.host == "overpass-api.de" else httpx.Response(200, json=OVERPASS)
    out = shops_near(*BOSTON, httpx.Client(transport=httpx.MockTransport(handler)))
    assert hosts == ["overpass-api.de", "overpass.kumi.systems"] and out
