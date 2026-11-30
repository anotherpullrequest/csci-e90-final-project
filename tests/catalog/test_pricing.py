import httpx
import pytest

from pokemanager.catalog.pricing import fetch_market_price, market_price

TCG = {"unit": "USD", "updated": "2026-11-29T16:33:46.964Z",
       "holofoil": {"marketPrice": 281.26, "lowPrice": 240}, "normal": {"marketPrice": 1.0}}


def test_prefers_holofoil():
    assert market_price({"pricing": {"tcgplayer": TCG}}) == (28126, "holofoil")


def test_falls_back_to_normal_then_reverse():
    assert market_price({"pricing": {"tcgplayer": {"normal": {"marketPrice": 0.25}}}}) == (25, "normal")
    assert market_price({"pricing": {"tcgplayer": {"reverse-holofoil": {"marketPrice": 3.5}}}}) == (350, "reverse-holofoil")


def test_null_market_price_falls_through():
    tcg = {"holofoil": {"marketPrice": None}, "normal": {"marketPrice": 0.12}}
    assert market_price({"pricing": {"tcgplayer": tcg}}) == (12, "normal")


def test_no_pricing_is_none():
    assert market_price({}) is None and market_price({"pricing": {"tcgplayer": None}}) is None
    assert market_price({"pricing": {"tcgplayer": {"holofoil": {"marketPrice": 0}}}}) is None


def test_fetch_404_is_none_and_hits_card_url():
    seen = []

    def h(req):
        seen.append(str(req.url))
        return httpx.Response(404)
    assert fetch_market_price("sv03.5-999", httpx.Client(transport=httpx.MockTransport(h))) is None
    assert seen == ["https://api.tcgdex.net/v2/en/cards/sv03.5-999"]


def test_fetch_ok_and_500_raises():
    ok = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json={"pricing": {"tcgplayer": TCG}})))
    assert fetch_market_price("x", ok) == (28126, "holofoil")
    bad = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(500)))
    with pytest.raises(httpx.HTTPError):
        fetch_market_price("x", bad)
