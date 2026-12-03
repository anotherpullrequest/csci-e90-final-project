"""Admin human-in-the-loop actions: approve or decline an exception to a denied return, and the approvals list.

An approval skips the Cedar return rules but never the hard checks in apply_refund (owner, item in order, not already
returned). The original deny row is never changed; each decision is a new admin_override row beside it.
"""
import html
import json
import time
from collections import Counter
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Form, HTTPException, Query, Request
from fastapi.responses import HTMLResponse

from pokemanager.gateway.rules import kebab
from pokemanager.gateway.tools import apply_refund
from pokemanager.models import User
from pokemanager.web.app import money
from pokemanager.web.auth import require_admin
from pokemanager.web.routes_admin import _render, overrides_by_target, user_emails
from pokemanager.web.security import same_origin

router = APIRouter(prefix="/admin")
APPROVABLE = {"return_window", "opened_sealed", "graded_final_sale", "refund_limit"}
REASON_MAX = 200


def approvable(row: dict) -> bool:
    matched = set(row.get("rules_matched") or [])
    return (row.get("tool") == "return_order" and row.get("decision") == "deny" and bool(matched)
            and matched <= APPROVABLE)


def _returned(repos, user_sub: str, order_id, item_id) -> bool:
    if any(r.get("order_id") == order_id and r.get("item_id") == item_id for r in repos.returns.list(user_sub)):
        return True
    order = repos.shop_orders.find(str(order_id)) if order_id else None
    return any(i.get("item_id") == item_id and i.get("returned") for i in (order or {}).get("items", []))


def pending_returns(repos, rows: list[dict]) -> list[dict]:
    """Approvable denied returns with no admin decision, newest per (user, order, item), item not yet returned."""
    answered = overrides_by_target(rows)
    newest: dict[tuple, dict] = {}
    for r in rows:
        if not approvable(r) or r.get("sk") in answered:
            continue
        a = r.get("agent_inputs") or {}
        key = (r["user_sub"], a.get("order_id"), a.get("item_id"))
        if key not in newest or (r["ts"], r["sk"]) > (newest[key]["ts"], newest[key]["sk"]):
            newest[key] = r
    # A later deny for the same item that was already answered also settles the older ones.
    settled = {(r["user_sub"], (r.get("agent_inputs") or {}).get("order_id"),
                (r.get("agent_inputs") or {}).get("item_id")) for r in rows if r.get("sk") in answered}
    out = [r for k, r in newest.items() if k not in settled and not _returned(repos, *k)]
    return sorted(out, key=lambda r: r["ts"], reverse=True)


def _fragment(text: str, ok: bool = True) -> HTMLResponse:
    return HTMLResponse(f'<p class="{"good" if ok else "bad"}">{html.escape(text, quote=False)}</p>')


def _decide(request: Request, user: User, user_sub: str, sk: str, reason: str, approve: bool) -> HTMLResponse:
    repos = request.app.state.deps.repos
    reason = reason.strip()
    if not reason or len(reason) > REASON_MAX:
        return _fragment(f"Give a short reason (1–{REASON_MAX} characters).", ok=False)
    row = repos.decisions.get(user_sub, sk)
    if row is None or not approvable(row):
        raise HTTPException(400, "not approvable")
    if any(r.get("overrides") == sk for r in repos.decisions.session(user_sub, row.get("session_id", "none"))):
        return _fragment("Can't approve: already decided by an admin.", ok=False)
    a = row.get("agent_inputs") or {}
    refund = None
    if approve:
        if not a.get("order_id") or not a.get("item_id"):
            return _fragment("Can't approve: the denied call has no order or item id.", ok=False)
        result = apply_refund(repos, user_sub, str(a["order_id"]), str(a["item_id"]), a.get("reason", ""),
                              int(time.time()), enforce_window=False)
        if not result.get("ok"):
            return _fragment(f"Can't approve: {result.get('error', 'refund failed')}.", ok=False)
        refund = int(result["refund_cents"])
    override = {"user_sub": user_sub, "session_id": row.get("session_id", "none"), "ts": int(time.time()),
                            "call_id": f"admin-{sk[-6:]}", "tool": "admin_override",
                            "decision": "approved" if approve else "declined", "overrides": sk,
                            "admin_sub": user.sub, "reason": reason, "refund_cents": refund,
                            "agent_inputs": a, "source": "admin", "rules_matched": [], "trusted_facts": {}}
    try:
        repos.decisions.record(override)
    except Exception as e:  # noqa: BLE001 - money may already have moved; never lose the trail silently
        print(json.dumps({"severity": "high", "admin_override_unrecorded": override, "error": str(e)}, default=str))
        return _fragment(f"{'Approved' if approve else 'Declined'}, but the audit record failed. Check the logs.",
                         ok=False)
    if approve:
        return _fragment(f"Approved by admin · {money(refund)} refunded.")
    return _fragment("Declined by admin. No refund.")


@router.post("/returns/approve", response_class=HTMLResponse, dependencies=[Depends(same_origin)])
def approve_return(request: Request, user_sub: str = Form(...), sk: str = Form(...), reason: str = Form(""),
                   user: User = Depends(require_admin)):
    return _decide(request, user, user_sub, sk, reason, approve=True)


@router.post("/returns/decline", response_class=HTMLResponse, dependencies=[Depends(same_origin)])
def decline_return(request: Request, user_sub: str = Form(...), sk: str = Form(...), reason: str = Form(""),
                   user: User = Depends(require_admin)):
    return _decide(request, user, user_sub, sk, reason, approve=False)


@router.get("/approvals", response_class=HTMLResponse)
def approvals(request: Request, user: User = Depends(require_admin), emails: dict = Depends(user_emails)):
    repos = request.app.state.deps.repos
    items = pending_returns(repos, repos.decisions.all_rows())
    return _render(request, "admin_approvals.html", {"user": user, "items": items, "emails": emails,
                                                     "kebab": kebab})


def usage_stats(rows: list[dict], orders: list, returns: list, now: int) -> dict:
    calls = [r for r in rows if r.get("tool") != "admin_override"]

    def sessions(window):
        return len({(r["user_sub"], r.get("session_id")) for r in calls
                    if window is None or int(r["ts"]) >= now - window})
    today = datetime.fromtimestamp(now, timezone.utc).date()
    days = [(today - timedelta(days=i)).isoformat() for i in range(13, -1, -1)]
    daily = {d: {"day": d, "allow": 0, "deny": 0} for d in days}
    for r in calls:
        d = datetime.fromtimestamp(int(r["ts"]), timezone.utc).date().isoformat()
        if d in daily and r.get("decision") in ("allow", "deny"):
            daily[d][r["decision"]] += 1
    denies = sum(1 for r in calls if r.get("decision") == "deny")
    rules = Counter(m for r in calls if r.get("decision") == "deny" for m in (r.get("rules_matched") or []))
    return {"active_users": len({r["user_sub"] for r in calls}), "sessions_24h": sessions(86400),
            "sessions_7d": sessions(7 * 86400), "sessions_all": sessions(None), "daily": list(daily.values()),
            "deny_rate": round(100 * denies / len(calls)) if calls else 0, "top_rules": rules.most_common(5),
            "per_tool": dict(sorted(Counter(r.get("tool") for r in calls).items())),
            "orders_count": len(orders), "returns_count": len(returns),
            "refunds_cents": sum(int(r.get("refund_cents") or 0) for r in returns)}


@router.get("/orders", response_class=HTMLResponse)
def orders(request: Request, user_: str = Query("", alias="user"), user: User = Depends(require_admin),
           emails: dict = Depends(user_emails)):
    repos = request.app.state.deps.repos
    returned = {(r["user_sub"], r.get("order_id"), r.get("item_id")) for r in repos.returns.all()}
    out = []
    for o in repos.shop_orders.all():
        items = o.get("items") or []
        out.append({"user_sub": o["user_sub"], "type": "Shop", "order_id": o["order_id"],
                    "what": ", ".join(i.get("name") or i.get("card_id") or i["item_id"] for i in items),
                    "cents": sum(int(i.get("price_cents") or 0) for i in items), "date": o.get("ordered_at", ""),
                    "returns": sum(1 for i in items if i.get("returned")
                                   or (o["user_sub"], o["order_id"], i["item_id"]) in returned)})
    for o in repos.market_orders.all():
        out.append({"user_sub": o["user_sub"], "type": "Marketplace", "order_id": o["order_id"],
                    "what": o.get("card_id", ""), "cents": int(o.get("price_cents") or 0),
                    "date": datetime.fromtimestamp(int(o.get("created_at") or 0), timezone.utc).date().isoformat(),
                    "returns": 0})
    if user_:
        out = [o for o in out if o["user_sub"] == user_]
    out.sort(key=lambda o: o["date"], reverse=True)
    return _render(request, "admin_orders.html", {"user": user, "orders": out, "emails": emails, "f_user": user_,
                                                  "users": sorted({o["user_sub"] for o in out} | ({user_} - {""}))})


@router.get("/usage", response_class=HTMLResponse)
def usage(request: Request, user: User = Depends(require_admin), emails: dict = Depends(user_emails)):
    repos = request.app.state.deps.repos
    rows = repos.decisions.all_rows()
    stats = usage_stats(rows, repos.shop_orders.all() + repos.market_orders.all(), repos.returns.all(),
                        int(time.time()))
    return _render(request, "admin_usage.html", {"user": user, "s": stats, "emails": emails,
                                                 "users": repos.decisions.users(
                                                     [r for r in rows if r.get("tool") != "admin_override"])})
