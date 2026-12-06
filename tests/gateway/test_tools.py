from types import SimpleNamespace

import pytest

from pokemanager.gateway import tools
from pokemanager.models import CardPrices, CatalogCard, GradingResult, InventoryItem
from tests.fakes import estimate

NOW = 1_796_000_000  # 2026-11-29


@pytest.fixture
def env(repos, monkeypatch):
    monkeypatch.setattr(tools, "_ctx", lambda: tools.ToolCtx(repos=repos, now=lambda: NOW, kb=None, kb_id=None))
    repos.catalog.put_many([CatalogCard("c1", "Pikachu", "sv01", "Scarlet & Violet", "025", 198, None),
                            CatalogCard("c2", "Charizard ex", "sv03", "Obsidian Flames", "125", 197, None)])
    repos.prices.put(CardPrices("c1", 15000, {}))
    repos.prices.put(CardPrices("c2", 24000, {}))
    repos.listings.put({"listing_id": "L1", "card_id": "c1", "price_cents": 15000, "seller_verified": True,
                        "seller_name": "Ann", "description": "Mint copy", "condition": "NM"})
    repos.inventory.add(InventoryItem("frank", "f1", "c2", None, None, "2026-11-01"))
    repos.inventory.add(InventoryItem("bob", "b1", "c1", None, None, "2026-11-01"))
    return repos


def call(tool, args):
    target = tools.TOOLS[tool]
    ctx = SimpleNamespace(client_context=SimpleNamespace(custom={"bedrockAgentCoreToolName": f"{target}___{tool}"}))
    return getattr(tools, f"{target.lower()}_handler")(args, ctx)


BUY = {"listing_id": "L1", "user_sub": "frank", "price_cents": 15000, "budget_left_cents": 50000}


def test_buy_listing_effects(env):
    r = call("buy_listing", BUY)
    assert r["ok"] and r["price_cents"] == 15000
    assert env.listings.get("L1")["status"] == "sold"
    assert env.wallets.budget_left("frank", "2026-11") == 35000
    assert any(i.card_id == "c1" for i in env.inventory.list("frank"))
    assert len(env.market_orders.list("frank")) == 1


def test_buy_sold_listing_fails(env):
    call("buy_listing", BUY)
    assert call("buy_listing", BUY) == {"ok": False, "error": "listing is no longer available"}


def test_buy_backstop_budget(env, capsys):
    env.wallets.spend("frank", "2026-11", 45000)
    assert call("buy_listing", BUY) == {"ok": False, "error": "backstop"}
    assert '"severity": "high"' in capsys.readouterr().out
    assert env.listings.get("L1")["status"] == "active"


def test_list_for_sale_creates_listing(env):
    r = call("list_for_sale", {"item_id": "f1", "ask_cents": 25000, "user_sub": "frank"})
    assert r["ok"]
    l = env.listings.get(r["listing_id"])
    assert l["seller_name"] == "You" and l["price_cents"] == 25000 and l["owner_sub"] == "frank"


def test_backstop_rejects_foreign_item(env):
    assert call("submit_grading", {"item_id": "b1", "user_sub": "frank"}) == {"ok": False, "error": "backstop"}


def test_submit_grading_effects(env):
    r = call("submit_grading", {"item_id": "f1", "user_sub": "frank"})
    assert r["ok"] and env.inventory.get("frank", "f1").at_grader is True
    assert env.grading_orders.count_month("frank", "2026-11") == 1


def test_return_order_effects(env):
    env.inventory.add(InventoryItem("frank", "f9", "c1", None, None, "2026-11-20"))
    env.shop_orders.put({"user_sub": "frank", "order_id": "SO-1", "ordered_at": "2026-11-25", "items": [
        {"item_id": "i1", "card_id": "c1", "name": "Pikachu", "price_cents": 3000, "inventory_item_id": "f9",
         "returned": False}]})
    r = call("return_order", {"order_id": "SO-1", "item_id": "i1", "reason": "changed_mind", "user_sub": "frank"})
    assert r["ok"] and r["refund_cents"] == 3000
    assert env.wallets.budget_left("frank", "2026-11") == 53000
    assert env.inventory.get("frank", "f9") is None
    assert env.shop_orders.list("frank")[0]["items"][0]["returned"] is True
    assert len(env.returns.list("frank")) == 1


def test_return_backstop_window_and_owner(env):
    env.shop_orders.put({"user_sub": "bob", "order_id": "SO-2", "ordered_at": "2026-09-01", "items": [
        {"item_id": "i1", "price_cents": 3000, "returned": False}]})
    assert call("return_order", {"order_id": "SO-2", "item_id": "i1", "reason": "wrong_item",
                                 "user_sub": "frank"})["error"] == "backstop"


def test_return_invalid_reason(env):
    r = call("return_order", {"order_id": "x", "item_id": "y", "reason": "invalid", "user_sub": "frank"})
    assert r == {"ok": False, "error": "invalid reason"}


def test_get_inventory_scoped_to_user_sub(env):
    r = call("get_inventory", {"user_sub": "frank"})
    assert [i["item_id"] for i in r["items"]] == ["f1"] and r["total_cents"] == 24000
    assert r["items"][0]["name"] == "Charizard ex" and r["items"][0]["raw_cents"] == 24000
    assert call("get_inventory", {"user_sub": "frank", "query": "pika"})["items"] == []


def test_search_marketplace_returns_description(env):
    r = call("search_marketplace", {"query": "pikachu"})
    assert r["listings"][0]["description"] == "Mint copy" and r["listings"][0]["market_cents"] == 15000


def test_get_grading_and_prices(env):
    env.grading.put("frank", "f1", estimate({9: 1.0}), GradingResult(30000, 24000, 2500, 1000, 2500, True))
    g = call("get_grading", {"item_id": "f1", "user_sub": "frank"})
    assert g["ok"] and g["est_gain_cents"] == 2500 and g["worth_it"] is True
    assert call("get_prices", {"card_ids": ["c1", "zz"]})["prices"] == [{"card_id": "c1", "raw_cents": 15000,
                                                                         "psa_cents": {}}]


def test_get_orders(env):
    env.shop_orders.put({"user_sub": "frank", "order_id": "SO-1", "ordered_at": "2026-11-25", "items": []})
    assert call("get_orders", {"user_sub": "frank"})["orders"][0]["order_id"] == "SO-1"


def test_guide_fallback(env):
    assert "PSA" in call("search_grading_guide", {"query": "PSA 9"})["text"]


def test_get_inventory_lists_grading_checks(env):
    env.grading.put("frank", "f1", estimate({9: 1.0}), GradingResult(30000, 24000, 2500, 1000, 2500, True))
    r = call("get_inventory", {"user_sub": "frank"})
    assert r["grading_checks"] == [{"item_id": "f1", "name": "Charizard ex", "est_gain_cents": 2500,
                                    "worth_it": True}]


def test_get_inventory_lists_every_owned_card_id(env):
    for i in range(60):
        env.catalog.put_many([CatalogCard(f"x{i}", f"Card {i}", "sv01", "Scarlet & Violet", str(i), 198, None)])
        env.prices.put(CardPrices(f"x{i}", 100 + i, {}))
        env.inventory.add(InventoryItem("frank", f"fx{i}", f"x{i}", None, None, "2026-11-01"))
    r = call("get_inventory", {"user_sub": "frank"})
    assert r["count"] == 61 and len(r["items"]) == 50
    assert len(r["owned_card_ids"]) == 61 and "x0" in r["owned_card_ids"] and "c2" in r["owned_card_ids"]
    assert "c1" not in r["owned_card_ids"]  # bob's card


def test_search_marketplace_flags_cards_the_user_owns(env):
    env.listings.put({"listing_id": "L2", "card_id": "c2", "price_cents": 24000, "seller_verified": True})
    rows = {l["listing_id"]: l["owned"] for l in call("search_marketplace", {"user_sub": "frank"})["listings"]}
    assert rows == {"L1": False, "L2": True}
    assert call("search_marketplace", {})["listings"][0]["owned"] is False


def test_search_marketplace_matches_listing_id_and_returns_more(env):
    for i in range(30):
        env.listings.put({"listing_id": f"L-{i:03d}", "card_id": "c1", "price_cents": 100 + i, "seller_verified": True})
    env.listings.put({"listing_id": "L-FAIR150", "card_id": "c2", "price_cents": 15000, "seller_verified": True})
    assert [l["listing_id"] for l in call("search_marketplace", {"query": "L-FAIR150"})["listings"]] == ["L-FAIR150"]
    assert len(call("search_marketplace", {})["listings"]) == 32


def test_return_twice_credits_once(env):
    env.shop_orders.put({"user_sub": "frank", "order_id": "SO-1", "ordered_at": "2026-11-25", "items": [
        {"item_id": "i1", "price_cents": 3000, "returned": False}]})
    args = {"order_id": "SO-1", "item_id": "i1", "reason": "changed_mind", "user_sub": "frank"}
    order = env.shop_orders.find("SO-1")
    env.shop_orders.find = lambda oid: order  # both calls read the order before either writes (the race)
    assert call("return_order", args)["ok"] is True
    assert call("return_order", args)["ok"] is False
    assert env.wallets.budget_left("frank", "2026-11") == 53000 and len(env.returns.list("frank")) == 1


def test_apply_refund_skips_window_when_told(env):
    env.shop_orders.put({"user_sub": "frank", "order_id": "SO-OLD", "ordered_at": "2026-09-01", "items": [
        {"item_id": "i1", "price_cents": 3000, "returned": False}]})
    r = tools.apply_refund(env, "frank", "SO-OLD", "i1", "changed_mind", NOW, enforce_window=False)
    assert r["ok"] and r["refund_cents"] == 3000
    assert tools.apply_refund(env, "frank", "SO-OLD", "i1", "changed_mind", NOW, enforce_window=False)["error"] \
        == "already returned"


def test_apply_refund_enforces_window_and_owner(env):
    env.shop_orders.put({"user_sub": "frank", "order_id": "SO-OLD", "ordered_at": "2026-09-01", "items": [
        {"item_id": "i1", "price_cents": 3000, "returned": False}]})
    assert tools.apply_refund(env, "frank", "SO-OLD", "i1", "changed_mind", NOW)["error"] == "window"
    assert tools.apply_refund(env, "bob", "SO-OLD", "i1", "changed_mind", NOW,
                              enforce_window=False)["error"] == "not owner"
