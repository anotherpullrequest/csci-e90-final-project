"""Marketplace: browse community listings and buy with a click. Buying goes through the Gateway with the user's own
token, so a click meets the same Cedar rules (and audit trail) as an assistant request."""
import time

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import HTMLResponse

from pokemanager.models import User
from pokemanager.repos.market import month_of
from pokemanager.web.auth import current_user
from pokemanager.web.gateway_client import GatewayClient, get_gateway
from pokemanager.web.routes_actions import outcome_html
from pokemanager.web.routes_chat import DictStore, chat_session_id, chat_store, tool_html
from pokemanager.web.routes_collection import tile_image
from pokemanager.web.security import same_origin
from pokemanager.web.tokens import access_token

router = APIRouter()


def collector(user: User = Depends(current_user)) -> User:
    if user.role == "admin":
        raise HTTPException(403, "collectors only")
    return user


def market_rows(repos, user_sub: str, q: str = "", set_id: str = "") -> list[dict]:
    listings = repos.listings.active()
    cards = {cid: repos.catalog.get(cid) for cid in {l["card_id"] for l in listings}}  # noqa: E741
    prices = repos.prices.get_many(list(cards)) if cards else {}
    needle = q.strip().casefold()
    rows = []
    for item in listings:
        card, p = cards.get(item["card_id"]), prices.get(item["card_id"])
        price, market = int(item["price_cents"]), (p.raw_cents if p else None)
        row = {"listing_id": item["listing_id"], "card_id": item["card_id"],
               "name": card.name if card else item["card_id"], "set_name": card.set_name if card else "",
               "set_id": card.set_id if card else "", "image": tile_image(card.image_url) if card else None,
               "price_cents": price, "market_cents": market,
               "pct": round(100 * (price - market) / market) if market else None,
               "condition": item.get("condition", ""), "seller": item.get("seller_name", ""),
               "verified": bool(item.get("seller_verified")), "description": item.get("description", ""),
               "mine": item.get("owner_sub") == user_sub}
        if needle and needle not in row["name"].casefold() and needle not in row["set_name"].casefold() \
                and needle != row["listing_id"].casefold():
            continue
        if set_id and row["set_id"] != set_id:
            continue
        rows.append(row)
    return sorted(rows, key=lambda r: (r["price_cents"], r["listing_id"]))


def cheapest_by_card(repos) -> dict[str, int]:
    out: dict[str, int] = {}
    for item in repos.listings.active():
        cid, price = item["card_id"], int(item["price_cents"])
        out[cid] = min(price, out.get(cid, price))
    return out


@router.get("/marketplace", response_class=HTMLResponse)
def marketplace(request: Request, q: str = "", set_: str = Query("", alias="set"), user: User = Depends(collector)):
    repos = request.app.state.deps.repos
    all_rows = market_rows(repos, user.sub)
    sets = sorted({(r["set_id"], r["set_name"]) for r in all_rows if r["set_id"]}, key=lambda s: s[1])
    return request.app.state.templates.TemplateResponse(request, "marketplace.html", {
        "user": user, "rows": market_rows(repos, user.sub, q, set_), "q": q, "set_id": set_, "sets": sets,
        "budget_left": repos.wallets.budget_left(user.sub, month_of(int(time.time())))})


@router.post("/listings/{listing_id}/buy", response_class=HTMLResponse, dependencies=[Depends(same_origin)])
async def buy(listing_id: str, user: User = Depends(collector), token: str = Depends(access_token),
              store: DictStore = Depends(chat_store), gateway: GatewayClient = Depends(get_gateway)):
    args = {"listing_id": listing_id}
    out = await gateway.call_tool(token, chat_session_id(store), "buy_listing", args, "button")
    store.set("chat_note", f"Clicked Buy on the Marketplace: buy_listing {listing_id} → {out.decision}")
    if out.decision == "deny" and out.confirmation:
        return HTMLResponse(tool_html({"tool": "buy_listing", "status": "deny", "rule": out.rule,
                                       "confirm": out.confirmation}))
    return HTMLResponse(outcome_html("buy_listing", args, out))
