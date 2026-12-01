"""Actions taken by a real click: Confirm, Return, Submit for grading. Each calls the Gateway with the user's token,
so a click and an agent request go through the same Cedar rules and the same audit trail."""
import html
import time

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse

from pokemanager.gateway.rules import kebab
from pokemanager.models import User
from pokemanager.web.app import money
from pokemanager.web.auth import current_user
from pokemanager.web.gateway_client import GatewayClient, ToolOutcome, get_gateway
from pokemanager.web.routes_chat import DictStore, chat_session_id, chat_store
from pokemanager.web.tokens import access_token

router = APIRouter()
EXPIRED = "This confirmation expired; ask again."


def same_origin(request: Request) -> None:
    """Reject cross-site form posts (cookies are SameSite=Lax; this closes the rest)."""
    origin = request.headers.get("origin")
    if origin and origin.rstrip("/") != request.app.state.settings.base_url.rstrip("/"):
        raise HTTPException(403, "cross-origin request")


def outcome_html(tool: str, args: dict, out: ToolOutcome, amount_cents: int | None = None) -> str:
    if out.decision == "deny":
        return f'<div class="tool deny">Not allowed: {html.escape(kebab(out.rule))}</div>'
    if out.decision == "error":
        return '<div class="tool err">That didn\'t work. Try again in a moment.</div>'
    r = out.result or {}
    if tool == "buy_listing":
        text = f"Bought {html.escape(str(args.get('listing_id')))} for {money(r.get('price_cents', amount_cents))}"
    elif tool == "list_for_sale":
        text = f"Listed for {money(r.get('ask_cents', amount_cents))}"
    elif tool == "submit_grading":
        text = "Submitted for grading"
    elif tool == "return_order":
        text = f"Return approved — {money(r.get('refund_cents'))} credited"
    else:
        text = "Done"
    return f'<div class="tool ok">{text}</div>'


@router.post("/confirmations/{confirmation_id}", response_class=HTMLResponse, dependencies=[Depends(same_origin)])
async def confirm(confirmation_id: str, request: Request, user: User = Depends(current_user),
                  token: str = Depends(access_token), store: DictStore = Depends(chat_store),
                  gateway: GatewayClient = Depends(get_gateway)):
    repo = request.app.state.deps.repos.pending_confirmations
    if not repo.confirm(confirmation_id, user.sub, int(time.time())):
        return HTMLResponse(f'<div class="tool err">{EXPIRED}</div>')
    row = repo.get(confirmation_id)
    tool, args, amount = row["tool"], row["args"], int(row["amount_cents"])
    out = await gateway.call_tool(token, chat_session_id(store), tool, args, "confirm")
    ids = " ".join(f"{k}={v}" for k, v in args.items() if k != "ask_cents")
    store.set("chat_note", f"User confirmed: {tool} {ids} for {money(amount)} → {out.decision}")
    return HTMLResponse(outcome_html(tool, args, out, amount))


REASONS = [("changed_mind", "Changed my mind"), ("shipping_damage", "Damaged in shipping"),
           ("unexpected_damage", "Damage I didn't expect"), ("wrong_item", "Wrong item"), ("defective", "Defective")]


@router.get("/orders", response_class=HTMLResponse)
def orders_page(request: Request, user: User = Depends(current_user)):
    orders = request.app.state.deps.repos.shop_orders.list(user.sub)
    return request.app.state.templates.TemplateResponse(request, "orders.html", {
        "user": user, "orders": orders, "reasons": REASONS})


@router.post("/orders/{order_id}/{item_id}/return", response_class=HTMLResponse, dependencies=[Depends(same_origin)])
async def return_item(order_id: str, item_id: str, request: Request, user: User = Depends(current_user),
                      token: str = Depends(access_token), store: DictStore = Depends(chat_store),
                      gateway: GatewayClient = Depends(get_gateway)):
    form = await request.form()
    args = {"order_id": order_id, "item_id": item_id, "reason": str(form.get("reason", ""))}
    out = await gateway.call_tool(token, chat_session_id(store), "return_order", args, "button")
    return HTMLResponse(outcome_html("return_order", args, out))


@router.post("/items/{item_id}/grade", response_class=HTMLResponse, dependencies=[Depends(same_origin)])
async def grade_item(item_id: str, user: User = Depends(current_user), token: str = Depends(access_token),
                     store: DictStore = Depends(chat_store), gateway: GatewayClient = Depends(get_gateway)):
    args = {"item_id": item_id}
    out = await gateway.call_tool(token, chat_session_id(store), "submit_grading", args, "button")
    return HTMLResponse(outcome_html("submit_grading", args, out))
