import pytest

from pokemanager.models import InventoryItem
from pokemanager.web.gateway_client import ToolOutcome
from tests.web.test_confirm import actions  # noqa: F401  (fixture)


@pytest.fixture
def orders(deps):
    deps.repos.shop_orders.put({"user_sub": "ash", "order_id": "SO-RECENT", "ordered_at": "2026-11-25", "items": [
        {"item_id": "single", "name": "Pikachu", "price_cents": 3000, "returned": False},
        {"item_id": "gone", "name": "Eevee", "price_cents": 500, "returned": True}]})
    deps.repos.shop_orders.put({"user_sub": "bob", "order_id": "SO-BOB", "ordered_at": "2026-11-25", "items": [
        {"item_id": "x", "name": "Mewtwo", "price_cents": 100, "returned": False}]})


def test_orders_lists_items(actions, orders):  # noqa: F811
    r = actions.get("/orders")
    assert r.status_code == 200 and "Pikachu" in r.text and "$30.00" in r.text and "Mewtwo" not in r.text
    assert 'hx-post="/orders/SO-RECENT/single/return"' in r.text and "Returned" in r.text
    assert "Damaged in shipping" in r.text
    assert 'id="order-SO-RECENT"' in r.text
    assert '<table class="order-items">' in r.text and '<td class="actions">' in r.text  # right-aligned Return column


def test_return_allow_fragment(actions, orders):  # noqa: F811
    actions.gw.outcome = ToolOutcome("allow", None, {"ok": True, "refund_cents": 3000}, "")
    r = actions.post("/orders/SO-RECENT/single/return", data={"reason": "changed_mind"})
    assert "Return approved — $30.00 credited" in r.text
    assert actions.gw.calls[0][2:] == ("return_order", {"order_id": "SO-RECENT", "item_id": "single",
                                                         "reason": "changed_mind"}, "button")


def test_return_deny_fragment(actions, orders):  # noqa: F811
    actions.gw.outcome = ToolOutcome("deny", "opened_sealed", None, "")
    assert "opened-sealed" in actions.post("/orders/SO-RECENT/single/return",
                                                        data={"reason": "changed_mind"}).text


def test_grade_button_calls_gateway_with_button_source(actions, deps):  # noqa: F811
    deps.repos.inventory.add(InventoryItem("ash", "g1", "sv03.5-199", None, None, "2026-11-01"))
    assert 'hx-post="/items/g1/grade"' in actions.get("/cards/g1").text
    actions.gw.outcome = ToolOutcome("deny", "no_grading_check", None, "")
    r = actions.post("/items/g1/grade")
    assert "Not allowed: The card hasn&#x27;t had a grading check yet." in r.text
    assert '<span class="rule">no-grading-check</span>' in r.text
    assert actions.gw.calls[0][2:] == ("submit_grading", {"item_id": "g1"}, "button")


def test_at_grader_hides_button(actions, deps):  # noqa: F811
    deps.repos.inventory.add(InventoryItem("ash", "g2", "sv03.5-199", None, None, "2026-11-01", at_grader=True))
    page = actions.get("/cards/g2").text
    assert "At grader" in page and "/items/g2/grade" not in page


def test_nav_has_orders(actions, deps):  # noqa: F811
    assert 'href="/orders"' in actions.get("/orders").text
