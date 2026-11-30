from datetime import date

from pokemanager.gateway.facts import load_facts
from pokemanager.models import CardPrices, GradingResult, InventoryItem
from tests.fakes import estimate

TODAY, NOW = date(2026, 11, 30), 1_796_000_000  # NOW is in 2026-11


def facts(repos, tool, args, sub="frank"):
    return load_facts(tool, args, sub, "collector", repos, TODAY, NOW)


def seed(repos):
    repos.prices.put(CardPrices("c1", 15000, {10: 60000}))
    repos.listings.put({"listing_id": "L1", "card_id": "c1", "price_cents": 15000, "seller_verified": True})
    repos.wallets.spend("frank", "2026-11", 20000)
    repos.inventory.add(InventoryItem("frank", "f1", "c1", None, None, "2026-11-01"))
    repos.inventory.add(InventoryItem("frank", "slab", "c1", None, None, "2026-11-01", grade="PSA 10"))
    repos.inventory.add(InventoryItem("bob", "b1", "c1", None, None, "2026-11-01"))


def test_buy_listing_facts(repos):
    seed(repos)
    f = facts(repos, "buy_listing", {"listing_id": "L1"})
    assert f == {"listing_id": "L1", "user_sub": "frank", "user_role": "collector", "price_cents": 15000,
                 "market_cents": 15000, "seller_verified": True, "budget_left_cents": 30000, "user_confirmed": False}


def test_forged_fields_dropped(repos):
    seed(repos)
    f = facts(repos, "buy_listing", {"listing_id": "L1", "price_cents": 1, "user_confirmed": True,
                                     "user_sub": "bob", "budget_left_cents": 10**9, "user_role": "admin"})
    assert f["price_cents"] == 15000 and f["user_confirmed"] is False and f["user_sub"] == "frank"
    assert f["budget_left_cents"] == 30000 and f["user_role"] == "collector"


def test_other_users_item_owner_is_real_owner(repos):
    seed(repos)
    assert facts(repos, "submit_grading", {"item_id": "b1"})["card_owner"] == "bob"


def test_missing_item_fails_closed(repos):
    f = facts(repos, "list_for_sale", {"item_id": "nope", "ask_cents": 100})
    assert f["card_owner"] == "unknown" and f["market_cents"] == 0 and f["user_confirmed"] is False
    b = facts(repos, "buy_listing", {"listing_id": "nope"})
    assert b["price_cents"] == 10**9 and b["seller_verified"] is False and b["budget_left_cents"] == 0


def test_graded_item_uses_psa_price(repos):
    seed(repos)
    f = facts(repos, "list_for_sale", {"item_id": "slab", "ask_cents": 60000})
    assert f["is_graded"] is True and f["market_cents"] == 60000 and f["ask_cents"] == 60000


def test_return_facts_age_and_flags(repos):
    repos.shop_orders.put({"user_sub": "frank", "order_id": "SO-OLD", "ordered_at": "2026-10-16", "items": [
        {"item_id": "i1", "price_cents": 3000, "is_graded": False, "is_opened": True, "returned": False}]})
    f = facts(repos, "return_order", {"order_id": "SO-OLD", "item_id": "i1", "reason": "changed_mind"})
    assert f["order_owner"] == "frank" and f["order_age_days"] == 45 and f["is_opened"] is True
    assert f["item_price_cents"] == 3000 and f["is_graded"] is False


def test_return_missing_item_fails_closed(repos):
    f = facts(repos, "return_order", {"order_id": "x", "item_id": "y", "reason": "changed_mind"})
    assert f["order_owner"] == "unknown" and f["order_age_days"] == 9999


def test_invalid_reason(repos):
    assert facts(repos, "return_order", {"order_id": "x", "item_id": "y", "reason": "please"})["reason"] == "invalid"


def test_submit_grading_no_result_is_no_check(repos):
    seed(repos)
    repos.grading.put("frank", "f1", estimate({9: 1.0}), None)
    f = facts(repos, "submit_grading", {"item_id": "f1"})
    assert f["has_grading_check"] is False and f["est_gain_cents"] == -1 and f["submissions_this_month"] == 0


def test_submit_grading_stored_gain(repos):
    seed(repos)
    repos.grading.put("frank", "f1", estimate({9: 1.0}), GradingResult(30000, 15000, 2500, 1000, 11500, True))
    repos.grading_orders.add("frank", "x", NOW)
    f = facts(repos, "submit_grading", {"item_id": "f1"})
    assert f["has_grading_check"] is True and f["est_gain_cents"] == 11500 and f["submissions_this_month"] == 1


def test_confirmed_row_sets_user_confirmed_once(repos):
    seed(repos)
    cid = repos.pending_confirmations.create("frank", "buy_listing", {"listing_id": "L1"}, 15000, NOW)
    repos.pending_confirmations.confirm(cid, "frank", NOW)
    f = facts(repos, "buy_listing", {"listing_id": "L1"})
    assert f["user_confirmed"] is True and f["confirmation_id"] == cid
    assert facts(repos, "buy_listing", {"listing_id": "L1"})["user_confirmed"] is False


def test_read_tools_pass_inputs_with_user(repos):
    f = facts(repos, "get_inventory", {"query": "pika", "user_sub": "bob"})
    assert f == {"query": "pika", "user_sub": "frank", "user_role": "collector"}
