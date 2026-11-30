from pokemanager.models import InventoryItem

NOW = 1_800_000_000


def test_wallet_missing_row_is_fresh_budget(repos):
    assert repos.wallets.budget_left("u1", "2026-11") == 50000


def test_wallet_spend_and_credit(repos):
    repos.wallets.spend("u1", "2026-11", 20000)
    repos.wallets.credit("u1", "2026-11", 3000)
    assert repos.wallets.budget_left("u1", "2026-11") == 33000
    assert repos.wallets.budget_left("u1", "2026-12") == 50000


def test_mark_sold_only_once(repos):
    repos.listings.put({"listing_id": "L1", "card_id": "c1", "price_cents": 100, "status": "active"})
    assert repos.listings.mark_sold("L1") is True
    assert repos.listings.mark_sold("L1") is False
    assert [l["listing_id"] for l in repos.listings.active()] == []


def test_confirmation_lifecycle(repos):
    args = {"listing_id": "L1"}
    cid = repos.pending_confirmations.create("u1", "buy_listing", args, 15000, NOW)
    assert repos.pending_confirmations.consume("u1", "buy_listing", args, NOW) is None  # not yet confirmed
    assert repos.pending_confirmations.confirm(cid, "u2", NOW) is False
    assert repos.pending_confirmations.confirm(cid, "u1", NOW) is True
    assert repos.pending_confirmations.consume("u1", "buy_listing", {"listing_id": "L2"}, NOW) is None
    assert repos.pending_confirmations.consume("u1", "buy_listing", args, NOW) == cid
    assert repos.pending_confirmations.consume("u1", "buy_listing", args, NOW) is None


def test_confirmation_expired(repos):
    cid = repos.pending_confirmations.create("u1", "buy_listing", {"listing_id": "L1"}, 15000, NOW)
    assert repos.pending_confirmations.confirm(cid, "u1", NOW + 601) is False


def test_shop_order_find_by_id_across_users(repos):
    repos.shop_orders.put({"user_sub": "bob", "order_id": "SO-1", "ordered_at": "2026-11-01", "items": [
        {"item_id": "i1", "price_cents": 3000, "returned": False}]})
    o = repos.shop_orders.find("SO-1")
    assert o["user_sub"] == "bob"
    repos.shop_orders.mark_returned("bob", "SO-1", "i1")
    assert repos.shop_orders.list("bob")[0]["items"][0]["returned"] is True
    assert repos.shop_orders.find("nope") is None


def test_inventory_find_by_item_id(repos):
    repos.inventory.add(InventoryItem("bob", "it-9", "c1", None, None, "2026-11-01", grade="PSA 10"))
    found = repos.inventory.find("it-9")
    assert found.user_sub == "bob" and found.grade == "PSA 10" and found.at_grader is False
    repos.inventory.set_at_grader("bob", "it-9")
    assert repos.inventory.get("bob", "it-9").at_grader is True
    assert repos.inventory.find("missing") is None


def test_grading_orders_count_month(repos):
    repos.grading_orders.add("u1", "it-1", NOW)
    assert repos.grading_orders.count_month("u1", "2027-01") == 1  # NOW is 2027-01-15
    assert repos.grading_orders.count_month("u1", "2026-12") == 0


def test_decisions_session_ordered(repos):
    for ts, cid in ((NOW + 2, "b"), (NOW + 1, "a")):
        repos.decisions.record({"user_sub": "u1", "session_id": "s1", "ts": ts, "call_id": cid, "tool": "x",
                                "decision": "allow"})
    rows = repos.decisions.session("u1", "s1")
    assert [r["call_id"] for r in rows] == ["a", "b"]
    assert repos.decisions.sessions("u1")[0]["session_id"] == "s1"
    assert repos.decisions.users()[0]["user_sub"] == "u1"


def test_stash_pop_once(repos):
    repos.decisions.stash("s1#1", {"tool": "buy_listing"}, NOW)
    assert repos.decisions.pop_stash("s1#1") == {"tool": "buy_listing"}
    assert repos.decisions.pop_stash("s1#1") is None


def test_decisions_same_second_same_call_id_both_kept_in_order(repos):
    for tool in ("get_orders", "buy_listing"):
        repos.decisions.record({"user_sub": "u1", "session_id": "s1", "ts": NOW, "call_id": "1", "tool": tool,
                                "decision": "allow"})
    assert [r["tool"] for r in repos.decisions.session("u1", "s1")] == ["get_orders", "buy_listing"]
