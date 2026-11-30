"""Trusted facts the request interceptor writes into tool arguments. The agent's own values are never trusted."""
import logging
from datetime import date

from pokemanager.gateway.rules import RETURN_REASONS
from pokemanager.repos.market import month_of

log = logging.getLogger(__name__)

# What the agent may send, per tool. Everything else it sends is dropped.
AGENT_INPUTS: dict[str, tuple[str, ...]] = {
    "get_inventory": ("set_id", "query"),
    "get_prices": ("card_ids",),
    "list_for_sale": ("item_id", "ask_cents"),
    "search_marketplace": ("query",),
    "buy_listing": ("listing_id",),
    "get_grading": ("item_id",),
    "search_grading_guide": ("query",),
    "submit_grading": ("item_id",),
    "get_orders": (),
    "return_order": ("order_id", "item_id", "reason"),
}
# Values that guarantee a deny, used when a fact can't be loaded.
FAIL_CLOSED = {
    "card_owner": "unknown", "order_owner": "unknown", "budget_left_cents": 0, "has_grading_check": False,
    "est_gain_cents": -1, "order_age_days": 9999, "user_confirmed": False, "market_cents": 0,
    "price_cents": 10**9, "seller_verified": False, "is_graded": False, "is_opened": True,
    "item_price_cents": 10**9, "submissions_this_month": 10**6,
}
TRUSTED: dict[str, tuple[str, ...]] = {
    "list_for_sale": ("card_owner", "market_cents", "is_graded", "user_confirmed"),
    "buy_listing": ("price_cents", "market_cents", "seller_verified", "budget_left_cents", "user_confirmed"),
    "get_grading": ("card_owner",),
    "submit_grading": ("card_owner", "has_grading_check", "est_gain_cents", "submissions_this_month"),
    "return_order": ("order_owner", "order_age_days", "item_price_cents", "is_graded", "is_opened"),
}


def agent_inputs(tool: str, args: dict) -> dict:
    return {k: args[k] for k in AGENT_INPUTS.get(tool, ()) if k in args}


def _int(v, default=0) -> int:
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


def _market(repos, card_id: str, grade: str | None) -> int:
    p = repos.prices.get(card_id)
    if p is None:
        return 0
    if grade and grade.upper().startswith("PSA "):
        n = _int(grade.split()[1], -1)
        if n in p.psa_cents:
            return p.psa_cents[n]
    return p.raw_cents


def _item(repos, user_sub: str, item_id: str):
    return repos.inventory.get(user_sub, item_id) or repos.inventory.find(item_id)


def _load(tool: str, a: dict, user_sub: str, repos, today: date, now: int) -> dict:
    month = month_of(now)
    if tool in ("list_for_sale", "get_grading", "submit_grading"):
        item = _item(repos, user_sub, str(a.get("item_id", "")))
        if item is None:
            return {}
        f = {"card_owner": item.user_sub}
        if tool == "list_for_sale":
            f |= {"market_cents": _market(repos, item.card_id, item.grade), "is_graded": bool(item.grade)}
        if tool == "submit_grading":
            g = repos.grading.get(item.user_sub, item.item_id)
            result = g[1] if g else None
            f |= {"has_grading_check": result is not None,
                  "est_gain_cents": result.est_gain_cents if result else -1,
                  "submissions_this_month": repos.grading_orders.count_month(user_sub, month)}
        return f
    if tool == "buy_listing":
        listing = repos.listings.get(str(a.get("listing_id", "")))
        if listing is None or listing.get("status") != "active":
            return {}
        return {"price_cents": int(listing["price_cents"]), "market_cents": _market(repos, listing["card_id"], None),
                "seller_verified": bool(listing.get("seller_verified")),
                "budget_left_cents": repos.wallets.budget_left(user_sub, month)}
    if tool == "return_order":
        order = repos.shop_orders.find(str(a.get("order_id", "")))
        item = next((i for i in (order or {}).get("items", []) if i["item_id"] == a.get("item_id")), None)
        if order is None or item is None or item.get("returned"):
            return {}
        age = (today - date.fromisoformat(order["ordered_at"])).days
        return {"order_owner": order["user_sub"], "order_age_days": age, "item_price_cents": int(item["price_cents"]),
                "is_graded": bool(item.get("is_graded")), "is_opened": bool(item.get("is_opened"))}
    return {}


def load_facts(tool: str, args: dict, user_sub: str, user_role: str, repos, today: date, now: int) -> dict:
    """The full rewritten arguments: allowed agent inputs + user identity + trusted facts (fail-closed)."""
    a = agent_inputs(tool, args or {})
    if "ask_cents" in a:
        a["ask_cents"] = _int(a["ask_cents"], 0)
    if tool == "return_order":
        a["reason"] = a.get("reason") if a.get("reason") in RETURN_REASONS else "invalid"
    out = {**a, "user_sub": user_sub, "user_role": user_role}
    trusted = TRUSTED.get(tool, ())
    if not trusted:
        return out
    try:
        loaded = _load(tool, a, user_sub, repos, today, now)
    except Exception:  # noqa: BLE001 - any failure must deny, not crash
        log.exception("fact load failed for %s", tool)
        loaded = {}
    for k in trusted:
        out[k] = loaded.get(k, FAIL_CLOSED[k])
    if "user_confirmed" in trusted:
        out["user_confirmed"] = False
        if loaded:
            try:
                cid = repos.pending_confirmations.consume(user_sub, tool, a, now)
            except Exception:  # noqa: BLE001
                log.exception("confirmation lookup failed")
                cid = None
            if cid:
                out["user_confirmed"], out["confirmation_id"] = True, cid
    return out
