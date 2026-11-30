"""Daily price refresh: record each catalog card's TCGplayer market price for today."""
from concurrent.futures import ThreadPoolExecutor

import httpx

from pokemanager.catalog.pricing import fetch_market_price


class RefreshError(Exception):
    """Every card failed: TCGdex is down or unreachable."""


def _one(repos, client: httpx.Client, card_id: str, today: str) -> str:
    for attempt in range(2):  # 1 retry
        try:
            found = fetch_market_price(card_id, client)
            break
        except httpx.HTTPError:
            if attempt:
                return "failed"
    if found is None:
        return "unpriced"
    cents, variant = found
    repos.price_history.put_point(card_id, today, cents, variant)
    repos.prices.set_raw(card_id, cents)
    return "priced"


def refresh_prices(repos, client: httpx.Client, today: str, concurrency: int = 8) -> dict:
    ids = [c.card_id for c in repos.catalog.all_cards()]
    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        outcomes = list(pool.map(lambda cid: _one(repos, client, cid, today), ids))
    counts = {"fetched": len(ids), **{k: outcomes.count(k) for k in ("priced", "unpriced", "failed")}}
    if counts["fetched"] and counts["failed"] == counts["fetched"]:
        raise RefreshError(f"all {counts['fetched']} price fetches failed")
    return counts
