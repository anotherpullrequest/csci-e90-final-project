"""Card and game shops near a point, from OpenStreetMap via the public Overpass API."""
import math

import httpx

OVERPASS = ("https://overpass-api.de/api/interpreter", "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
            "https://overpass.kumi.systems/api/interpreter")
BOSTON = (42.3601, -71.0589)
UA = {"User-Agent": "PokeManagerDemo/1.0"}


class ShopsError(Exception):
    """Overpass failed or returned something unreadable."""


def _km(lat1, lon1, lat2, lon2) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(a))


def shops_near(lat: float, lon: float, client: httpx.Client, radius_m: int = 10000, limit: int = 8,
               timeout: float = 20) -> list[dict]:
    query = (f'[out:json][timeout:15];nwr["shop"~"^(games|collector|toys|comics)$"]["name"]'
             f"(around:{int(radius_m)},{lat:.4f},{lon:.4f});out center 40;")
    elements, err = None, None
    for url in OVERPASS:  # the main server is often at capacity; the mirror serves the same data
        try:
            r = client.post(url, data={"data": query}, headers=UA, timeout=timeout)
            r.raise_for_status()
            elements = r.json()["elements"]
            break
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as e:
            err = e
    if elements is None:
        raise ShopsError(type(err).__name__) from err
    out = []
    for el in elements:
        tags = el.get("tags") or {}
        pos = el if "lat" in el else el.get("center") or {}
        if not tags.get("name") or "lat" not in pos:
            continue
        addr = " ".join(x for x in (tags.get("addr:housenumber"), tags.get("addr:street")) if x)
        out.append({"name": tags["name"], "lat": pos["lat"], "lon": pos["lon"],
                    "distance_km": round(_km(lat, lon, pos["lat"], pos["lon"]), 1), "address": addr,
                    "osm_url": f"https://www.openstreetmap.org/{el.get('type', 'node')}/{el.get('id')}"})
    out.sort(key=lambda s: s["distance_km"])
    return out[:limit]
