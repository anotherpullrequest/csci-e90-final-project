"""Daily price refresh: record each catalog card's TCGplayer market price for today."""
import logging
from concurrent.futures import ThreadPoolExecutor

import httpx

from pokemanager.catalog.pricing import fetch_market_price

log = logging.getLogger(__name__)
FAILED = "failed"


class RefreshError(Exception):
    """Every card failed: TCGdex is down or unreachable."""


def _fetch(client: httpx.Client, card_id: str):
    """(cents, variant), None for no price, or FAILED. Never raises: one bad card must not fail the run."""
    for attempt in range(2):  # 1 retry
        try:
            return fetch_market_price(card_id, client)
        except Exception as e:  # noqa: BLE001 — bad HTTP, non-JSON body, odd JSON shape
            if attempt:
                log.warning("price fetch failed card=%s error=%s", card_id, type(e).__name__)
                return FAILED


def refresh_prices(repos, client: httpx.Client, today: str, concurrency: int = 8) -> dict:
    """Fetch prices concurrently (httpx.Client is thread-safe); write to DynamoDB on this thread only,
    because boto3 resources are not thread-safe."""
    pinned = repos.prices.pinned_ids()  # demo prices stay fixed
    ids = [c.card_id for c in repos.catalog.all_cards() if c.card_id not in pinned]
    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        results = list(pool.map(lambda cid: _fetch(client, cid), ids))
    counts = {"fetched": len(ids), "priced": 0, "unpriced": 0, "failed": 0}
    for card_id, found in zip(ids, results):
        if found == FAILED:
            counts["failed"] += 1
        elif found is None:
            counts["unpriced"] += 1
        else:
            cents, variant = found
            repos.price_history.put_point(card_id, today, cents, variant)
            repos.prices.set_raw(card_id, cents)
            counts["priced"] += 1
    if counts["fetched"] and counts["failed"] == counts["fetched"]:
        raise RefreshError(f"all {counts['fetched']} price fetches failed")
    return counts
