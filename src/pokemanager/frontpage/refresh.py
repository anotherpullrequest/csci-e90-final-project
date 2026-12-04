"""Daily front-page refresh. A source that fails or comes back empty leaves its previous row untouched."""
import logging

import httpx

from pokemanager.frontpage.feeds import FeedError, fetch_news, merge_news, pick_drops
from pokemanager.frontpage.shops import BOSTON, ShopsError, shops_near

log = logging.getLogger(__name__)
FAILED = "failed"


def refresh_front_page(repos, client: httpx.Client, now: int) -> dict:
    counts: dict = {}
    try:
        pool = fetch_news(client)
    except FeedError as e:
        log.warning("news refresh failed: %s", e)
        counts["news"] = counts["drops"] = FAILED
    else:
        news, drops = merge_news(pool, limit=12), pick_drops(pool)
        for kind, items in (("news", news), ("drops", drops)):
            if items:
                repos.frontpage.put(kind, items, now)
            counts[kind] = len(items)
    try:
        shops = shops_near(*BOSTON, client)
    except ShopsError as e:
        log.warning("shops refresh failed: %s", e)
        counts["shops#boston"] = FAILED
    else:
        if shops:
            repos.frontpage.put("shops#boston", shops, now)
        counts["shops#boston"] = len(shops)
    return counts
