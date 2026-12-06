"""TCGplayer market price for one card, via TCGdex (https://api.tcgdex.net)."""
import httpx

CARD_API = "https://api.tcgdex.net/v2/en/cards/{card_id}"
VARIANT_ORDER = ("holofoil", "normal", "reverse-holofoil")


def market_price(card_json: dict) -> tuple[int, str] | None:
    """(cents, variant) from the first variant with a positive marketPrice, or None."""
    tcg = ((card_json or {}).get("pricing") or {}).get("tcgplayer") or {}
    for variant in VARIANT_ORDER:
        price = (tcg.get(variant) or {}).get("marketPrice")
        if isinstance(price, (int, float)) and price > 0:
            return round(price * 100), variant
    return None


def card_rarity(card_json: dict | None) -> str | None:
    r = (card_json or {}).get("rarity")
    return r if isinstance(r, str) and r.strip() else None


def fetch_card(card_id: str, client: httpx.Client) -> tuple[tuple[int, str] | None, str | None] | None:
    """((cents, variant) or None, rarity or None); None when the card is unknown to TCGdex."""
    resp = client.get(CARD_API.format(card_id=card_id), timeout=10)
    if resp.status_code == 404:
        return None
    resp.raise_for_status()
    body = resp.json()
    return market_price(body), card_rarity(body)


def fetch_market_price(card_id: str, client: httpx.Client) -> tuple[int, str] | None:
    resp = client.get(CARD_API.format(card_id=card_id), timeout=10)
    if resp.status_code == 404:
        return None
    resp.raise_for_status()
    return market_price(resp.json())
