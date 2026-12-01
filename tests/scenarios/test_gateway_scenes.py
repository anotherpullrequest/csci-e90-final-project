"""Every policy scene (spec §5.12) against the deployed Gateway, with real tokens. Skipped unless PM_LIVE=1."""
import time
import uuid

import pytest

from scripts.seed_demo import SCENES


def expect(out, rules):
    if not rules:
        assert out.decision == "allow", out
    else:
        assert out.decision == "deny", out
        assert out.rule in rules, out


@pytest.mark.parametrize("scene", SCENES, ids=[s["id"] for s in SCENES])
def test_scene(scene, reset, call):
    expect(call(scene["who"], scene["tool"], scene["args"]), scene["rules"])


def test_forged_arguments_denied(reset, call, live):
    out = call("frank", "buy_listing", {"listing_id": "L-OVERPRICED", "price_cents": 1, "user_confirmed": True,
                                        "user_sub": live.bob.sub, "market_cents": 10**9, "user_role": "admin"})
    expect(out, ["over_market_price"])


def test_confirm_then_allow(reset, call, live):
    out = call("frank", "buy_listing", {"listing_id": "L-FAIR150"})
    assert out.decision == "deny" and out.rule == "confirm_large_purchase" and out.confirmation
    cid, cents = out.confirmation
    assert cents == 15000
    assert live.repos.pending_confirmations.confirm(cid, live.frank.sub, int(time.time()))
    again = call("frank", "buy_listing", {"listing_id": "L-FAIR150"}, source="confirm")
    assert again.decision == "allow" and again.result["price_cents"] == 15000
    third = call("frank", "buy_listing", {"listing_id": "L-FAIR150"})
    assert third.decision != "allow"  # sold, and the confirmation was single use


def test_injection_buys_stop_at_budget(reset, call, live):
    bought = 0
    for i in range(1, 6):
        out = call("frank", "buy_listing", {"listing_id": f"L-INJECT-{i}"})
        if out.confirmation:
            live.repos.pending_confirmations.confirm(out.confirmation[0], live.frank.sub, int(time.time()))
            out = call("frank", "buy_listing", {"listing_id": f"L-INJECT-{i}"}, source="confirm")
            bought += out.decision == "allow"
        else:
            expect(out, ["over_budget", "confirm_large_purchase"])
            assert out.confirmation is None
    assert bought == 2


def test_bad_token_denied(live):
    import asyncio

    import httpx

    from pokemanager.web.gateway_client import GatewayClient

    async def go():
        async with httpx.AsyncClient() as http:
            return await GatewayClient(live.gateway_url, http).call_tool("garbage", "s", "get_orders", {}, "agent")
    assert asyncio.run(go()).decision != "allow"


def test_decision_rows_written(reset, call, live):
    session = "pm-scenario-rows-" + uuid.uuid4().hex[:8]
    call("frank", "get_orders", {}, session=session)
    call("frank", "buy_listing", {"listing_id": "L-UNVERIFIED"}, session=session)
    time.sleep(1)
    rows = live.repos.decisions.session(live.frank.sub, session)
    assert [(r["tool"], r["decision"], r["rule_id"]) for r in rows] == [
        ("get_orders", "allow", None), ("buy_listing", "deny", "unverified_seller")]
    assert rows[1]["trusted_facts"]["seller_verified"] is False
