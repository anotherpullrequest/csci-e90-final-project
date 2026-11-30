"""TCGdex catalog fetch (https://api.tcgdex.net)."""
import httpx

from pokemanager.models import CatalogCard

API = "https://api.tcgdex.net/v2/en/sets/{set_id}"
SERIES_API = "https://api.tcgdex.net/v2/en/series/{series_id}"


def normalize_local_id(local_id: str) -> str:
    """TCGdex keeps leading zeros ("025"); photos are matched without them."""
    return local_id.lstrip("0") or "0"


def fetch_set(set_id: str, client: httpx.Client) -> list[CatalogCard]:
    resp = client.get(API.format(set_id=set_id), timeout=30)
    resp.raise_for_status()
    data = resp.json()
    count = int(data["cardCount"]["official"])
    serie = data.get("serie") or {}
    return [
        CatalogCard(
            card_id=c["id"],
            name=c["name"],
            set_id=data["id"],
            set_name=data["name"],
            local_id=normalize_local_id(str(c["localId"])),
            set_card_count=count,
            image_url=f"{c['image']}/high.png" if c.get("image") else None,
            series_id=serie.get("id"),
            series_name=serie.get("name"),
            release_date=data.get("releaseDate"),
        )
        for c in data["cards"]
    ]


def fetch_series_set_ids(series_id: str, client: httpx.Client) -> list[str]:
    """Set ids in a TCGdex series (e.g. "sv"), in API order."""
    resp = client.get(SERIES_API.format(series_id=series_id), timeout=30)
    resp.raise_for_status()
    return [s["id"] for s in resp.json()["sets"]]
