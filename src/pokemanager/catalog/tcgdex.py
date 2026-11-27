"""TCGdex catalog fetch (https://api.tcgdex.net)."""
import httpx

from pokemanager.models import CatalogCard

API = "https://api.tcgdex.net/v2/en/sets/{set_id}"


def normalize_local_id(local_id: str) -> str:
    """TCGdex keeps leading zeros ("025"); photos are matched without them."""
    return local_id.lstrip("0") or "0"


def fetch_set(set_id: str, client: httpx.Client) -> list[CatalogCard]:
    resp = client.get(API.format(set_id=set_id), timeout=30)
    resp.raise_for_status()
    data = resp.json()
    count = int(data["cardCount"]["official"])
    return [
        CatalogCard(
            card_id=c["id"],
            name=c["name"],
            set_id=data["id"],
            set_name=data["name"],
            local_id=normalize_local_id(str(c["localId"])),
            set_card_count=count,
            image_url=f"{c['image']}/high.png" if c.get("image") else None,
        )
        for c in data["cards"]
    ]
