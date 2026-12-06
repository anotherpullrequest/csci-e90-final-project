"""Gateway tool Lambdas, one handler per target. Arguments arrive already rewritten by the interceptor.

Action tools repeat the ownership, budget and return-window checks as a backstop; a backstop rejection on a call
Cedar allowed should never happen and is logged as severity=high.
"""
import json
import os
import time
import uuid
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Any, Callable

from pokemanager.gateway.rules import RETURN_REASONS, TOOLS
from pokemanager.models import InventoryItem
from pokemanager.repos.market import month_of

__all__ = ["TOOLS", "collection_handler", "market_handler", "grading_handler", "shop_handler"]


@dataclass
class ToolCtx:
    repos: Any
    now: Callable[[], int]
    kb: Any
    kb_id: str | None


_CTX: ToolCtx | None = None


def _ctx() -> ToolCtx:
    global _CTX
    if _CTX is None:
        import boto3

        from pokemanager.repos.tables import TABLE_SPECS, build_repos
        region = os.environ.get("REGION") or os.environ.get("AWS_REGION", "us-east-1")
        names = {n: os.environ[f"TABLE_{n.upper()}"] for n in TABLE_SPECS if f"TABLE_{n.upper()}" in os.environ}
        kb_id = os.environ.get("KB_ID") or None
        _CTX = ToolCtx(build_repos(boto3.resource("dynamodb", region_name=region), names), lambda: int(time.time()),
                       boto3.client("bedrock-agent-runtime", region_name=region) if kb_id else None, kb_id)
    return _CTX


def _backstop(tool: str, args: dict, why: str) -> dict:
    print(json.dumps({"severity": "high", "backstop": tool, "why": why, "user_sub": args.get("user_sub")}))
    return {"ok": False, "error": "backstop"}


def _names(repos, card_ids) -> dict:
    return {cid: repos.catalog.get(cid) for cid in set(card_ids)}


# ---- Collection -----------------------------------------------------------------------------------------------

def get_inventory(c: ToolCtx, a: dict) -> dict:
    repos = c.repos
    items = repos.inventory.list(a["user_sub"])
    cards = {i.card_id: repos.catalog.get(i.card_id) for i in items}
    prices = repos.prices.get_many([i.card_id for i in items]) if items else {}
    rows = []
    for i in items:
        card = cards.get(i.card_id)
        p = prices.get(i.card_id)
        rows.append({"item_id": i.item_id, "card_id": i.card_id, "name": card.name if card else i.card_id,
                     "set": card.set_name if card else None, "set_id": card.set_id if card else None,
                     "raw_cents": p.raw_cents if p else None, "grade": i.grade, "at_grader": i.at_grader})
    total = sum(r["raw_cents"] or 0 for r in rows)
    q = (a.get("query") or "").casefold()
    if q:
        rows = [r for r in rows if q in r["name"].casefold()]
    if a.get("set_id"):
        rows = [r for r in rows if r["set_id"] == a["set_id"]]
    rows.sort(key=lambda r: r["raw_cents"] or 0, reverse=True)
    names = {i.item_id: (cards.get(i.card_id).name if cards.get(i.card_id) else i.card_id) for i in items}
    checks = [{"item_id": iid, "name": names.get(iid, iid), "est_gain_cents": int(res["est_gain_cents"]),
               "worth_it": bool(res["worth_it"])}
              for iid, res in sorted(repos.grading.results(a["user_sub"]).items()) if iid in names]
    # items is capped at 50 rows; owned_card_ids is every card the user owns, so "do I own X" stays answerable.
    return {"ok": True, "count": len(rows), "total_cents": total, "items": rows[:50],
            "owned_card_ids": sorted({i.card_id for i in items}), "grading_checks": checks}


def get_prices(c: ToolCtx, a: dict) -> dict:
    ids = [str(x) for x in (a.get("card_ids") or [])][:25]
    found = c.repos.prices.get_many(ids) if ids else {}
    return {"ok": True, "prices": [{"card_id": p.card_id, "raw_cents": p.raw_cents, "psa_cents": p.psa_cents}
                                   for cid in ids if (p := found.get(cid))]}


def list_for_sale(c: ToolCtx, a: dict) -> dict:
    item = c.repos.inventory.get(a["user_sub"], str(a.get("item_id")))
    if item is None:
        return _backstop("list_for_sale", a, "not owner")
    lid = f"L-U-{uuid.uuid4().hex[:8]}"
    c.repos.listings.put({"listing_id": lid, "card_id": item.card_id, "price_cents": int(a["ask_cents"]),
                          "seller_name": "You", "seller_verified": True, "owner_sub": a["user_sub"],
                          "item_id": item.item_id, "condition": item.grade or "NM", "description": ""})
    return {"ok": True, "listing_id": lid, "ask_cents": int(a["ask_cents"])}


# ---- Market ---------------------------------------------------------------------------------------------------

def search_marketplace(c: ToolCtx, a: dict) -> dict:
    listings = c.repos.listings.active()
    cards = _names(c.repos, [l["card_id"] for l in listings])
    owned = {i.card_id for i in c.repos.inventory.list(a["user_sub"])} if a.get("user_sub") else set()
    q = (a.get("query") or "").casefold()
    rows = []
    for l in listings:
        card = cards.get(l["card_id"])
        name = card.name if card else l["card_id"]
        if q and q not in name.casefold() and q not in (card.set_name.casefold() if card else "") \
                and q != l["listing_id"].casefold():
            continue
        rows.append({"listing_id": l["listing_id"], "card_id": l["card_id"], "name": name,
                     "set": card.set_name if card else None, "price_cents": l["price_cents"],
                     "condition": l.get("condition"), "seller": l.get("seller_name"),
                     "seller_verified": bool(l.get("seller_verified")), "description": l.get("description", ""),
                     "owned": l["card_id"] in owned})
    prices = c.repos.prices.get_many([r["card_id"] for r in rows]) if rows else {}
    for r in rows:
        p = prices.get(r["card_id"])
        r["market_cents"] = p.raw_cents if p else None
    rows.sort(key=lambda r: r["price_cents"])
    return {"ok": True, "listings": rows[:40]}


def buy_listing(c: ToolCtx, a: dict) -> dict:
    repos, now = c.repos, c.now()
    listing = repos.listings.get(str(a.get("listing_id")))
    if listing is None or listing.get("status") != "active":
        return {"ok": False, "error": "listing is no longer available"}
    price, month = int(listing["price_cents"]), month_of(now)
    if price > repos.wallets.budget_left(a["user_sub"], month):
        return _backstop("buy_listing", a, "budget")
    if not repos.listings.mark_sold(listing["listing_id"]):
        return {"ok": False, "error": "listing is no longer available"}
    item_id = f"buy-{uuid.uuid4().hex[:10]}"
    today = datetime.fromtimestamp(now, timezone.utc).date().isoformat()
    repos.inventory.add(InventoryItem(a["user_sub"], item_id, listing["card_id"], None, None, today))
    repos.wallets.spend(a["user_sub"], month, price)
    oid = repos.market_orders.add(a["user_sub"], {"listing_id": listing["listing_id"], "card_id": listing["card_id"],
                                                  "price_cents": price, "item_id": item_id, "created_at": now})
    return {"ok": True, "order_id": oid, "item_id": item_id, "card_id": listing["card_id"], "price_cents": price,
            "budget_left_cents": repos.wallets.budget_left(a["user_sub"], month)}


# ---- Grading --------------------------------------------------------------------------------------------------

def get_grading(c: ToolCtx, a: dict) -> dict:
    g = c.repos.grading.get(a["user_sub"], str(a.get("item_id")))
    if g is None:
        return {"ok": False, "error": "no grading check for this item"}
    est, res = g
    out = {"ok": True, "item_id": a.get("item_id"), "grade_low": est.grade_low, "grade_high": est.grade_high,
           "confidence": est.confidence}
    if res:
        out |= {"est_gain_cents": res.est_gain_cents, "worth_it": res.worth_it, "raw_cents": res.raw_cents,
                "expected_graded_cents": res.expected_graded_cents, "fee_cents": res.fee_cents,
                "shipping_cents": res.shipping_cents}
    return out


def search_grading_guide(c: ToolCtx, a: dict) -> dict:
    from pokemanager.grading.guide import retrieve_guide
    return {"ok": True, "text": retrieve_guide(str(a.get("query", "")), c.kb, c.kb_id, max_chars=3000)}


def submit_grading(c: ToolCtx, a: dict) -> dict:
    item = c.repos.inventory.get(a["user_sub"], str(a.get("item_id")))
    if item is None:
        return _backstop("submit_grading", a, "not owner")
    oid = c.repos.grading_orders.add(a["user_sub"], item.item_id, c.now())
    c.repos.inventory.set_at_grader(a["user_sub"], item.item_id)
    return {"ok": True, "grading_order_id": oid, "item_id": item.item_id}


# ---- Shop -----------------------------------------------------------------------------------------------------

def get_orders(c: ToolCtx, a: dict) -> dict:
    return {"ok": True, "orders": c.repos.shop_orders.list(a["user_sub"])}


def apply_refund(repos, user_sub: str, order_id: str, item_id: str, reason: str, now: int,
                 enforce_window: bool = True) -> dict:
    """Refund one Shop order item. Shared by the return_order tool and the admin's approved exception.

    Hard checks always apply (owner, item in order, not already returned, valid reason); the 30-day window only when
    enforce_window is set. The conditional write in returns.add stops a double refund."""
    if reason not in RETURN_REASONS:
        return {"ok": False, "error": "invalid reason"}
    order = repos.shop_orders.find(str(order_id))
    item = next((i for i in (order or {}).get("items", []) if i["item_id"] == item_id), None)
    if order is None or item is None or order["user_sub"] != user_sub:
        return {"ok": False, "error": "not owner"}
    if item.get("returned"):
        return {"ok": False, "error": "already returned"}
    today = datetime.fromtimestamp(now, timezone.utc).date()
    if enforce_window and (today - date.fromisoformat(order["ordered_at"])).days > 30:
        return {"ok": False, "error": "window"}
    refund = int(item["price_cents"])
    if repos.returns.add(user_sub, {"order_id": order["order_id"], "item_id": item["item_id"],
                                    "reason": reason, "refund_cents": refund, "created_at": now}) is None:
        return {"ok": False, "error": "already returned"}
    repos.wallets.credit(user_sub, month_of(now), refund)
    repos.shop_orders.mark_returned(user_sub, order["order_id"], item["item_id"])
    if item.get("inventory_item_id"):
        repos.inventory.delete(user_sub, item["inventory_item_id"])
    return {"ok": True, "refund_cents": refund, "order_id": order["order_id"], "item_id": item["item_id"]}


def return_order(c: ToolCtx, a: dict) -> dict:
    r = apply_refund(c.repos, a["user_sub"], str(a.get("order_id")), a.get("item_id"), a.get("reason"), c.now())
    if r.get("error") == "not owner":
        return _backstop("return_order", a, "not owner")
    if r.get("error") == "window":
        return _backstop("return_order", a, "window")
    return r


_IMPL = {name: globals()[name] for name in TOOLS}


def _dispatch(target: str, event: dict, context) -> dict:
    custom = getattr(getattr(context, "client_context", None), "custom", None) or {}
    full = custom.get("bedrockAgentCoreToolName", "")
    tool = full.split("___", 1)[1] if "___" in full else full
    if TOOLS.get(tool) != target:
        return {"ok": False, "error": f"unknown tool {tool!r}"}
    return _IMPL[tool](_ctx(), event or {})


def collection_handler(event, context):
    return _dispatch("Collection", event, context)


def market_handler(event, context):
    return _dispatch("Market", event, context)


def grading_handler(event, context):
    return _dispatch("Grading", event, context)


def shop_handler(event, context):
    return _dispatch("Shop", event, context)
