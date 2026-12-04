import json

import pytest

from pokemanager.gateway import interceptor
from pokemanager.gateway.jwt_verify import role_from_claims, verify_access_token
from pokemanager.models import CardPrices
from tests.gateway.conftest import CLIENT, POOL, REGION

NOW = 1_796_000_000


@pytest.fixture
def env(repos, jwks, monkeypatch):
    monkeypatch.setattr(interceptor, "_context", lambda: interceptor.Ctx(
        repos=repos, region=REGION, pool=POOL, client=CLIENT, jwks=jwks, now=lambda: NOW))
    repos.prices.put(CardPrices("c1", 15000, {}))
    repos.listings.put({"listing_id": "L1", "card_id": "c1", "price_cents": 15000, "seller_verified": True})
    repos.prices.put(CardPrices("c9", 40000, {}))
    repos.listings.put({"listing_id": "L9", "card_id": "c9", "price_cents": 40000, "seller_verified": True})
    return repos


def req_event(token, tool="Market___buy_listing", args=None, rid=7, method="tools/call", headers=None):
    body = {"jsonrpc": "2.0", "id": rid, "method": method,
            "params": {"name": tool, "arguments": args if args is not None else {"listing_id": "L1"}}}
    h = {"Authorization": f"Bearer {token}", "X-Pm-Session": "sess-1", **(headers or {})}
    return {"mcp": {"gatewayRequest": {"headers": h, "body": body}}}


def resp_event(token, body, rid=7, headers=None):
    e = req_event(token, rid=rid, headers=headers)
    e["mcp"]["gatewayResponse"] = {"statusCode": 200, "body": body, "headers": {}, "path": "/mcp"}
    return e


def deny_body(rule, rid=7):
    return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32002, "message":
            f"Tool Execution Denied: Tool call not allowed due to policy enforcement "
            f"[Policy evaluation denied due to {rule}-abc123xyz]"}}


OK_BODY = {"jsonrpc": "2.0", "id": 7, "result": {"content": [{"type": "text", "text": '{"ok": true}'}]}}


def test_verify_and_role(make_token, jwks):
    c = verify_access_token(make_token(groups=["admin"]), region=REGION, user_pool_id=POOL, client_id=CLIENT, jwks=jwks)
    assert c["sub"] == "frank" and role_from_claims(c) == "admin"
    assert role_from_claims({"cognito:groups": ["collector"]}) == "collector"
    with pytest.raises(PermissionError):
        verify_access_token(make_token(token_use="id"), region=REGION, user_pool_id=POOL, client_id=CLIENT, jwks=jwks)
    with pytest.raises(PermissionError):
        verify_access_token(make_token(client_id="other"), region=REGION, user_pool_id=POOL, client_id=CLIENT,
                            jwks=jwks)


def args_out(result):
    return result["mcp"]["transformedGatewayRequest"]["body"]["params"]["arguments"]


def test_request_overwrites_forged_fields(env, make_token):
    out = interceptor.handler(req_event(make_token(), args={"listing_id": "L1", "price_cents": 1,
                                                           "user_confirmed": True, "user_sub": "bob",
                                                           "user_role": "admin"}), None)
    a = args_out(out)
    assert a["user_sub"] == "frank" and a["price_cents"] == 15000 and a["user_confirmed"] is False
    assert a["user_role"] == "collector"


def test_request_bad_token_fails_closed(env):
    a = args_out(interceptor.handler(req_event("not-a-jwt", tool="Grading___submit_grading",
                                               args={"item_id": "x"}), None))
    assert a["user_role"] == "none" and a["card_owner"] == "unknown" and a["user_sub"] == "anonymous"


def test_request_non_tool_call_passthrough(env, make_token):
    e = req_event(make_token(), method="tools/list")
    out = interceptor.handler(e, None)
    assert out["mcp"]["transformedGatewayRequest"]["body"] == e["mcp"]["gatewayRequest"]["body"]


def run_call(env, make_token, body, **kw):
    t = make_token()
    interceptor.handler(req_event(t, **{k: v for k, v in kw.items() if k in ("args", "headers")}), None)
    return interceptor.handler(resp_event(t, body, headers=kw.get("headers")), None)


def test_response_deny_records_rule(env, make_token):
    run_call(env, make_token, deny_body("over_market_price"))
    [row] = env.decisions.session("frank", "sess-1")
    assert row["decision"] == "deny" and row["rule_id"] == "over_market_price" and row["tool"] == "buy_listing"
    assert row["source"] == "agent" and row["agent_inputs"] == {"listing_id": "L1"}
    assert row["trusted_facts"]["price_cents"] == 15000


def test_response_allow_records(env, make_token):
    run_call(env, make_token, OK_BODY, headers={"X-Pm-Source": "button"})
    [row] = env.decisions.session("frank", "sess-1")
    assert row["decision"] == "allow" and row["rule_id"] is None and row["source"] == "button"


def test_response_confirm_only_rules_creates_confirmation(env, make_token):
    out = run_call(env, make_token, deny_body("confirm_large_purchase"))
    msg = out["mcp"]["transformedGatewayResponse"]["body"]["error"]["message"]
    import re
    m = re.search(r"\[confirm:([0-9a-f-]+):(\d+)\]", msg)
    assert m and m.group(2) == "15000"
    c = env.pending_confirmations.get(m.group(1))
    assert c["user_sub"] == "frank" and c["tool"] == "buy_listing" and c["args"] == {"listing_id": "L1"}


def test_response_mixed_rules_no_confirmation(env, make_token):
    env.wallets.spend("frank", "2026-11", 45000)  # 5000 left; L9 costs 40000 → over_budget + confirm
    out = run_call(env, make_token, deny_body("confirm_large_purchase"), args={"listing_id": "L9"})
    msg = out["mcp"]["transformedGatewayResponse"]["body"]["error"]["message"]
    assert "[confirm:" not in msg
    [row] = env.decisions.session("frank", "sess-1")
    assert sorted(row["rules_matched"]) == ["confirm_large_purchase", "over_budget"]


def test_response_unparseable_body_is_error(env, make_token):
    out = run_call(env, make_token, "<html>oops</html>")
    assert out["mcp"]["transformedGatewayResponse"]["body"] == "<html>oops</html>"
    [row] = env.decisions.session("frank", "sess-1")
    assert row["decision"] == "error"


def test_response_tool_error_result_is_error(env, make_token):
    body = {"jsonrpc": "2.0", "id": 7, "result": {"isError": True, "content": [{"type": "text", "text": "boom"}]}}
    run_call(env, make_token, body)
    assert env.decisions.session("frank", "sess-1")[0]["decision"] == "error"


def test_response_output_has_only_status_and_body(env, make_token):
    out = run_call(env, make_token, OK_BODY)
    assert set(out["mcp"]["transformedGatewayResponse"]) == {"statusCode", "body"}


def test_decision_row_has_no_email(env, make_token):
    t = make_token(email="frank@example.com")
    interceptor.handler(req_event(t), None)
    interceptor.handler(resp_event(t, OK_BODY), None)
    assert "example.com" not in json.dumps(env.decisions.session("frank", "sess-1"), default=str)


def test_parse_decision():
    assert interceptor.parse_decision(OK_BODY) == ("allow", None)
    assert interceptor.parse_decision(deny_body("ownership")) == ("deny", "ownership")
    assert interceptor.parse_decision({"error": {"code": -1, "message": "nope"}}) == ("error", None)


def test_parse_decision_lists_several_policies():
    body = {"error": {"code": -32002, "message": "Tool Execution Denied: Tool call not allowed due to policy "
            "enforcement [Policy evaluation denied due to over_market_price-6539vttoar, "
            "confirm_large_purchase-3qho96g6wk, over_budget-vzu13hteuc]"}}
    assert interceptor.parse_decision(body) == ("deny", "over_market_price")
    assert interceptor.denied_rules(body) == ["over_market_price", "confirm_large_purchase", "over_budget"]


def test_confirmation_args_are_normalized(env, make_token):
    from pokemanager.models import InventoryItem
    env.prices.put(CardPrices("c5", 60000, {10: 60000}))
    env.inventory.add(InventoryItem("frank", "slab", "c5", None, None, "2026-11-01", grade="PSA 10"))
    t = make_token()
    e = req_event(t, tool="Collection___list_for_sale", args={"item_id": "slab", "ask_cents": "60000"})
    interceptor.handler(e, None)
    r = resp_event(t, deny_body("confirm_graded_listing"))
    r["mcp"]["gatewayRequest"]["body"]["params"]["name"] = "Collection___list_for_sale"
    out = interceptor.handler(r, None)
    import re
    cid = re.search(r"\[confirm:([0-9a-f-]+):", out["mcp"]["transformedGatewayResponse"]["body"]["error"]["message"]).group(1)
    assert env.pending_confirmations.get(cid)["args"] == {"item_id": "slab", "ask_cents": 60000}


def test_decision_row_records_raw_inputs_and_overlapping_trusted(env, make_token):
    run_call(env, make_token, deny_body("over_market_price"), args={"listing_id": "L1", "price_cents": 1})
    [row] = env.decisions.session("frank", "sess-1")
    assert row["raw_inputs"]["price_cents"] == 1
    assert row["trusted_facts"]["price_cents"] == 15000
    assert row["raw_inputs"]["listing_id"] == "L1"
