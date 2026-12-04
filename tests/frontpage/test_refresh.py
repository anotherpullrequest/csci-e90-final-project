import json
from pathlib import Path

import httpx

from pokemanager.frontpage.refresh import refresh_front_page

FIX = Path(__file__).parents[1] / "fixtures"
OVERPASS = {"elements": [{"type": "node", "id": 1, "lat": 42.36, "lon": -71.06, "tags": {"name": "Comic Stop"}}]}


def make_client(feeds="ok", overpass=200):
    def handler(req):
        url = str(req.url)
        if "overpass" in url:
            return httpx.Response(overpass, content=json.dumps(OVERPASS).encode())
        if feeds == "html":
            return httpx.Response(200, content=b"<html><body>not a feed")
        if feeds == "nodrops":
            return httpx.Response(200, content=b'<rss version="2.0"><channel><item><title>Top Eevee cards</title>'
                                               b"<link>https://x/1</link><pubDate>Tue, 01 Dec 2026 08:00:00 +0000"
                                               b"</pubDate></item></channel></rss>")
        name = "pokemonblog.xml" if "pokemonblog" in url else "google_news.xml"
        return httpx.Response(200, content=(FIX / name).read_bytes())
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_refresh_writes_all_three_rows(repos):
    r = refresh_front_page(repos, make_client(), now=1764633600)
    news = repos.frontpage.get("news")
    assert news["fetched_at"] == 1764633600 and 0 < len(news["items"]) <= 12
    assert [d["title"] for d in repos.frontpage.get("drops")["items"]] == [
        "Prismatic Evolutions restock coming to Target", "Ascended Heroes prerelease dates announced & more"]
    assert repos.frontpage.get("shops#boston")["items"][0]["name"] == "Comic Stop"
    assert r == {"news": len(news["items"]), "drops": 2, "shops#boston": 1}


def test_refresh_keeps_previous_row_on_bad_feed(repos):
    repos.frontpage.put("news", [{"title": "old"}], 1)
    repos.frontpage.put("drops", [{"title": "oldd"}], 1)
    r = refresh_front_page(repos, make_client(feeds="html"), now=2)
    assert r["news"] == "failed" and r["drops"] == "failed"
    assert repos.frontpage.get("news") == {"kind": "news", "items": [{"title": "old"}], "fetched_at": 1}
    assert repos.frontpage.get("drops")["items"] == [{"title": "oldd"}]


def test_refresh_shops_failure_does_not_block_news(repos):
    r = refresh_front_page(repos, make_client(overpass=504), now=3)
    assert r["shops#boston"] == "failed" and repos.frontpage.get("news")
    assert repos.frontpage.get("shops#boston") is None


def test_refresh_empty_drops_keeps_previous(repos):
    repos.frontpage.put("drops", [{"title": "oldd"}], 1)
    r = refresh_front_page(repos, make_client(feeds="nodrops"), now=4)
    assert r["drops"] == 0 and repos.frontpage.get("drops")["items"] == [{"title": "oldd"}]


def test_frontpage_floats_round_trip(repos):
    repos.frontpage.put("shops#boston", [{"name": "x", "lat": 42.36, "distance_km": 1.2}], 5)
    item = repos.frontpage.get("shops#boston")["items"][0]
    assert item["lat"] == 42.36 and item["distance_km"] == 1.2
