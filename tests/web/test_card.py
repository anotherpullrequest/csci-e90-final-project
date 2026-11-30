from pokemanager.models import InventoryItem


def test_card_page_shows_math_and_recommendation(client, graded_item):
    t = client.get(f"/cards/{graded_item}").text
    assert "Likely PSA 8–9" in t and "$90.00" in t and "Worth grading" in t
    for amount in ("$225.00", "$100.00", "$25.00", "$10.00"):
        assert amount in t
    assert "55/45" in t and "Corners" in t
    assert "photos/ash/u1/front.jpg" in t and "photos/ash/u1/back.jpg" in t
    assert "Submit for grading" in t and "disabled" in t


def test_card_page_not_worth_it(client, deps, graded_item):
    from pokemanager.models import GradingResult
    est, _ = deps.repos.grading.get("ash", graded_item)
    deps.repos.grading.put("ash", graded_item, est, GradingResult(4000, 2500, 2500, 1000, -2000, False))
    t = client.get(f"/cards/{graded_item}").text
    assert "Not worth grading" in t and "-$20.00" in t


def test_card_page_without_prices(client, graded_item_no_prices):
    assert "No price data" in client.get(f"/cards/{graded_item_no_prices}").text


def test_card_page_without_grading(client, deps):
    deps.repos.inventory.add(InventoryItem("ash", "ng", "sv03.5-199", None, None, "2026-11-27T00:00:00Z"))
    t = client.get("/cards/ng").text
    assert "Charizard ex" in t and "No grading estimate" in t


def test_other_users_card_is_404(client, misty_item):
    assert client.get(f"/cards/{misty_item}").status_code == 404


def test_card_page_shows_variant_and_chart(client, deps):
    deps.repos.inventory.add(InventoryItem("ash", "v1", "sv03.5-199", None, None, "2026-11-27T00:00:00Z"))
    deps.repos.price_history.put_point("sv03.5-199", "2026-11-29", 28126, "reverse-holofoil")
    t = client.get("/cards/v1").text
    assert "Variant: Reverse holo" in t and "/api/items/v1/history" in t and "chart.js@4.4.1" in t


def test_card_page_without_history_has_no_variant_line(client, deps):
    deps.repos.inventory.add(InventoryItem("ash", "v2", "sv03.5-025", None, None, "2026-11-27T00:00:00Z"))
    t = client.get("/cards/v2").text
    assert "Variant:" not in t and "/api/items/v2/history" in t
