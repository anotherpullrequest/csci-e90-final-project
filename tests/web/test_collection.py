import re

import pytest


def test_collection_shows_total(client, seeded):
    t = client.get("/").text
    assert "$125.00" in t and "Charizard ex" in t and "https://img/199/low.webp" in t


def test_collection_empty(client):
    assert "No cards yet" in client.get("/").text


def test_photo_links_last_an_hour(client, deps):
    from urllib.parse import parse_qs, urlparse

    from pokemanager.web.routes_collection import photo_url
    q = parse_qs(urlparse(photo_url(deps, "photos/ash/u1/front.jpg")).query)
    if "X-Amz-Expires" in q:
        assert q["X-Amz-Expires"] == ["3600"]
    else:
        import time
        assert int(q["Expires"][0]) - time.time() > 3000


def test_collection_has_chart_and_set_progress(client, seeded):
    t = client.get("/").text
    assert 'id="chart-portfolio"' in t and "chart.js@4.4.1" in t and "/api/portfolio" in t
    assert "2 / 3" in t and "collected" in t
    assert 'data-range="1M"' in t and 'class="range selected" data-range="1M"' in t


def test_collection_empty_has_no_chart(client):
    t = client.get("/").text
    assert "No cards yet" in t and "chart-portfolio" not in t


@pytest.fixture
def series_catalog(deps):
    from pokemanager.models import CatalogCard
    sv = ("sv", "Scarlet & Violet", "2023-09-22")
    deps.repos.catalog.put_many([
        CatalogCard("sv03.5-199", "Charizard ex", "sv03.5", "151", "199", 165, "https://img/199/high.png", *sv),
        CatalogCard("sv03.5-006", "Charizard ex", "sv03.5", "151", "6", 165, "https://img/006/high.png", *sv),
        CatalogCard("sv03.5-025", "Pikachu", "sv03.5", "151", "25", 165, "https://img/025/high.png", *sv),
        CatalogCard("30th-001", "Pikachu", "30th", "30th Celebration", "1", 128, None, "me", "Mega Evolution",
                    "2026-09-16"),
    ])


def test_collection_groups_and_filter_select(client, seeded, series_catalog):
    t = client.get("/").text
    assert '<select name="filter"' in t and 'label="Scarlet &amp; Violet"' in t and 'label="Mega Evolution"' in t
    assert "<h3" in t and "151" in t and "2 / 3" in t
    assert 'value="set:30th"' in t and 'value="series:sv"' in t


def test_show_missing_marks_tiles(client, seeded, series_catalog):
    t = client.get("/?set=sv03.5&missing=1").text
    assert t.count('class="tile missing"') == 1 and "https://img/025/low.webp" in t
    assert re.search(r'<input[^>]*name="missing"[^>]*checked', t)
    assert 'value="set:sv03.5" selected' in t


def test_missing_switch_disabled_without_set(client, seeded, series_catalog):
    t = client.get("/").text
    assert re.search(r'<input[^>]*name="missing"[^>]*disabled', t)
    assert "Pick a set to see what&#39;s missing" in t or "Pick a set to see what's missing" in t


def test_filter_param_maps_to_set(client, seeded, series_catalog):
    a, b = client.get("/?filter=set:sv03.5&missing=1").text, client.get("/?set=sv03.5&missing=1").text
    assert a.count('class="tile missing"') == b.count('class="tile missing"') == 1


def test_series_filter_param(client, deps, seeded, series_catalog):
    from pokemanager.models import InventoryItem
    deps.repos.inventory.add(InventoryItem("ash", "p30", "30th-001", None, None, "2026-11-20T00:00:00Z"))
    t = client.get("/?filter=series:me").text
    assert "30th Celebration" in t and "/cards/p30" in t and "/cards/i0" not in t


def test_unknown_set_param_renders_all(client, seeded, series_catalog):
    r = client.get("/?set=bogus&series=xy&filter=set:nope")
    assert r.status_code == 200 and "/cards/i0" in r.text and "/cards/i1" in r.text


def test_tiles_use_small_images(client, seeded, series_catalog):
    t = client.get("/?set=sv03.5&missing=1").text
    assert "https://img/025/low.webp" in t and "https://img/199/low.webp" in t and "high.png" not in t


def test_missing_tile_links_to_marketplace(client, seeded, series_catalog, deps):
    deps.repos.listings.put({"listing_id": "L-P", "card_id": "sv03.5-025", "price_cents": 1250, "status": "active",
                             "seller_name": "CardBarn", "seller_verified": True})
    t = client.get("/?set=sv03.5&missing=1").text
    assert "For sale from $12.50" in t and 'href="/marketplace?q=Pikachu"' in t


def test_collection_sort_select_and_value_order(client, seeded):
    t = client.get("/?sort=value").text
    assert 'name="sort"' in t and 'value="value" selected' in t and 'value="rarity"' in t
    assert re.search(r'<option value="number"[^>]*>', t)


def test_tile_images_fall_back_when_the_scan_is_missing(client, deps):
    """TCGdex lists a few cards (30th-R/B/G Mew) whose image asset 404s: the tile shows a placeholder, not alt text."""
    from pokemanager.models import InventoryItem
    deps.repos.inventory.add(InventoryItem("ash", "m1", "sv03.5-199", None, None, "2026-11-20T00:00:00Z"))
    html = client.get("/").text
    assert html.count('class="tile') >= 1
    for tag in re.findall(r"<img [^>]*>", html):
        if "/high.png" in tag:
            assert "onerror=" in tag and "'ph'" in tag


def test_card_page_says_a_grading_check_comes_first(client, deps):
    from pokemanager.models import InventoryItem
    deps.repos.inventory.add(InventoryItem("ash", "m2", "sv03.5-199", None, None, "2026-11-20T00:00:00Z"))
    html = client.get("/cards/m2").text
    assert "No grading estimate for this card." in html and "Needs a grading check first" in html


def test_chart_follows_the_set_filter(client, seeded):
    html = client.get("/?filter=set:sv03.5").text
    assert 'data-url="/api/portfolio?filter=set%3Asv03.5"' in html
    assert "151 only" in html and 'class="muted chart-scope"' in html
    assert '(root.dataset.url.indexOf("?") >= 0 ? "&" : "?")' in html
    assert 'data-url="/api/portfolio"' in client.get("/").text
