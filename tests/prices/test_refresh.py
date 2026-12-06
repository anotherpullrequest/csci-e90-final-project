from collections import Counter

import httpx
import pytest

from pokemanager.models import CardPrices, CatalogCard
from pokemanager.prices.refresh import RefreshError, refresh_prices

TODAY = "2026-11-30"


def cards(repos, *ids):
    repos.catalog.put_many([CatalogCard(i, i, "s", "Set", i, 3, None) for i in ids])


def client(routes: dict, hits: Counter):
    """routes: card_id -> response factory (price float, None for no pricing, or an int status)."""
    def h(req):
        cid = req.url.path.rsplit("/", 1)[-1]
        hits[cid] += 1
        r = routes[cid]
        if isinstance(r, int):
            return httpx.Response(r)
        body = {} if r is None else {"pricing": {"tcgplayer": {"holofoil": {"marketPrice": r}}}}
        return httpx.Response(200, json=body)
    return httpx.Client(transport=httpx.MockTransport(h))


def test_refresh_writes_point_and_raw_keeps_psa(repos):
    cards(repos, "A", "B", "C")
    repos.prices.put(CardPrices("A", 100, {9: 30000}))
    counts = refresh_prices(repos, client({"A": 281.26, "B": 1.0, "C": None}, Counter()), TODAY)
    h = repos.price_history.get("A")
    assert h.points == {TODAY: 28126} and h.variant == "holofoil"
    assert repos.prices.get("A") == CardPrices("A", 28126, {9: 30000})
    assert counts == {"fetched": 3, "priced": 2, "unpriced": 1, "failed": 0, "rarity": 0}


def test_unpriced_card_is_skipped(repos):
    cards(repos, "C")
    counts = refresh_prices(repos, client({"C": None}, Counter()), TODAY)
    assert repos.price_history.get("C") is None and repos.prices.get("C") is None and counts["unpriced"] == 1


def test_404_card_is_unpriced_not_failed(repos):
    cards(repos, "A", "Z")
    counts = refresh_prices(repos, client({"A": 2.0, "Z": 404}, Counter()), TODAY)
    assert counts == {"fetched": 2, "priced": 1, "unpriced": 1, "failed": 0, "rarity": 0}


def test_one_failure_does_not_fail_run(repos):
    cards(repos, "A", "B", "X")
    hits = Counter()
    counts = refresh_prices(repos, client({"A": 2.0, "B": 3.0, "X": 500}, hits), TODAY)
    assert counts["failed"] == 1 and counts["priced"] == 2 and hits["X"] == 2
    assert repos.price_history.get("B").points == {TODAY: 300}


def test_all_failures_raise(repos):
    cards(repos, "X", "Y")
    with pytest.raises(RefreshError):
        refresh_prices(repos, client({"X": 500, "Y": 503}, Counter()), TODAY)


def test_refresh_twice_same_day_overwrites(repos):
    cards(repos, "A")
    refresh_prices(repos, client({"A": 1.0}, Counter()), TODAY)
    refresh_prices(repos, client({"A": 2.0}, Counter()), TODAY)
    assert repos.price_history.get("A").points == {TODAY: 200}


def test_non_json_or_odd_body_is_a_card_failure_not_a_crash(repos):
    cards(repos, "A", "J", "L")

    def h(req):
        cid = req.url.path.rsplit("/", 1)[-1]
        if cid == "J":
            return httpx.Response(200, text="<html>oops</html>")
        if cid == "L":
            return httpx.Response(200, json=[1, 2])
        return httpx.Response(200, json={"pricing": {"tcgplayer": {"normal": {"marketPrice": 1.0}}}})
    counts = refresh_prices(repos, httpx.Client(transport=httpx.MockTransport(h)), TODAY)
    assert counts == {"fetched": 3, "priced": 1, "unpriced": 0, "failed": 2, "rarity": 0}


def test_repo_writes_happen_on_the_calling_thread(repos):
    import threading
    cards(repos, "A", "B", "C", "D")
    threads = set()
    real_put = repos.price_history.put_point

    def spy(*a, **k):
        threads.add(threading.get_ident())
        return real_put(*a, **k)
    repos.price_history.put_point = spy
    refresh_prices(repos, client({"A": 1.0, "B": 2.0, "C": 3.0, "D": 4.0}, Counter()), TODAY)
    assert threads == {threading.get_ident()}


def test_refresh_skips_pinned(repos):
    cards(repos, "A", "B")
    repos.prices.put(CardPrices("A", 24000, {}, pinned=True))
    hits = Counter()
    counts = refresh_prices(repos, client({"A": 1.0, "B": 2.0}, hits), TODAY)
    assert repos.prices.get("A").raw_cents == 24000 and hits["A"] == 0
    assert repos.price_history.get("A") is None
    assert counts["fetched"] == 1 and counts["priced"] == 1


def test_refresh_records_rarity_from_the_same_fetch(repos):
    cards(repos, "A", "B")

    def h(req):
        cid = req.url.path.rsplit("/", 1)[-1]
        body = {"rarity": "Double rare", "pricing": {"tcgplayer": {"holofoil": {"marketPrice": 2.0}}}} if cid == "A" else {}
        return httpx.Response(200, json=body)
    counts = refresh_prices(repos, httpx.Client(transport=httpx.MockTransport(h)), TODAY)
    assert counts["rarity"] == 1 and counts["priced"] == 1 and counts["unpriced"] == 1
    assert repos.catalog.get("A").rarity == "Double rare" and repos.catalog.get("B").rarity is None
