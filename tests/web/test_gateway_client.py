import asyncio
import json

import httpx

from pokemanager.web.gateway_client import GatewayClient, parse_tool_response
from pokemanager.web.tokens import refresh_if_needed
from tests.fakes import test_settings


def run(coro):
    return asyncio.run(coro)


def gw(handler):
    return GatewayClient("https://gw.example/mcp", httpx.AsyncClient(transport=httpx.MockTransport(handler)))


def ok(result):
    return {"jsonrpc": "2.0", "id": 1, "result": {"content": [{"type": "text", "text": json.dumps(result)}]}}


def deny(rule, extra=""):
    return {"jsonrpc": "2.0", "id": 1, "error": {"code": -32002, "message":
            f"Tool Execution Denied: [Policy evaluation denied due to {rule}-x1y2z3]{extra}"}}


def test_call_tool_allow():
    out = run(gw(lambda r: httpx.Response(200, json=ok({"ok": True, "price_cents": 5}))).call_tool(
        "tok", "s1", "buy_listing", {"listing_id": "L1"}, "button"))
    assert out.decision == "allow" and out.result == {"ok": True, "price_cents": 5} and out.rule is None


def test_tool_result_not_ok_is_error():
    out = parse_tool_response(ok({"ok": False, "error": "backstop"}))
    assert out.decision == "error" and out.message == "backstop"


def test_call_tool_deny_parses_rule():
    out = run(gw(lambda r: httpx.Response(200, json=deny("over_market_price"))).call_tool(
        "tok", "s1", "buy_listing", {"listing_id": "L1"}, "agent"))
    assert out.decision == "deny" and out.rule == "over_market_price" and out.confirmation is None


def test_call_tool_confirm_tag():
    cid = "123e4567-e89b-12d3-a456-426614174000"
    out = parse_tool_response(deny("confirm_large_purchase", f" [confirm:{cid}:15000]"))
    assert out.confirmation == (cid, 15000)


def test_http_failure_is_error():
    out = run(gw(lambda r: httpx.Response(502, text="bad gateway")).call_tool("t", "s", "get_orders", {}, "button"))
    assert out.decision == "error"


def test_headers_sent():
    seen = {}

    def h(req):
        seen.update(req.headers)
        seen["body"] = json.loads(req.content)
        return httpx.Response(200, json=ok({"ok": True}))
    run(gw(h).call_tool("tok", "s1", "return_order", {"order_id": "SO"}, "button"))
    assert seen["authorization"] == "Bearer tok" and seen["x-pm-session"] == "s1" and seen["x-pm-source"] == "button"
    assert seen["body"]["method"] == "tools/call"
    assert seen["body"]["params"] == {"name": "Shop___return_order", "arguments": {"order_id": "SO"}}


def test_refreshes_expired_token():
    seen = {}

    def h(req):
        seen["form"] = req.content.decode()
        seen["url"] = str(req.url)
        return httpx.Response(200, json={"access_token": "new", "id_token": "id2", "expires_in": 3600})
    http = httpx.AsyncClient(transport=httpx.MockTransport(h))
    data = {"access_token": "old", "refresh_token": "r1", "expires_at": 1000}
    new = run(refresh_if_needed(data, test_settings(), http, now=2000))
    assert new["access_token"] == "new" and new["expires_at"] == 5600 and new["refresh_token"] == "r1"
    assert "grant_type=refresh_token" in seen["form"] and seen["url"] == "https://auth.example.com/oauth2/token"


def test_fresh_token_not_refreshed():
    def h(req):
        raise AssertionError("should not call")
    data = {"access_token": "a", "refresh_token": "r", "expires_at": 9999}
    assert run(refresh_if_needed(data, test_settings(), httpx.AsyncClient(transport=httpx.MockTransport(h)),
                                 now=2000)) is None


def test_deny_with_several_policies():
    body = {"jsonrpc": "2.0", "id": 1, "error": {"code": -32002, "message":
            "Tool Execution Denied: [Policy evaluation denied due to over_budget-vzu13hteuc, "
            "confirm_large_purchase-3qho96g6wk]"}}
    out = parse_tool_response(body)
    assert out.decision == "deny" and out.rule == "over_budget" and out.rules == ["over_budget", "confirm_large_purchase"]


def test_each_call_has_unique_rpc_id():
    ids = []

    def h(req):
        ids.append(json.loads(req.content)["id"])
        return httpx.Response(200, json=ok({"ok": True}))
    g = gw(h)
    run(g.call_tool("t", "s", "get_orders", {}, "button"))
    run(g.call_tool("t", "s", "get_orders", {}, "button"))
    assert ids[0] != ids[1]


def test_refresh_margin_covers_a_long_turn():
    from pokemanager.web.tokens import REFRESH_MARGIN
    assert REFRESH_MARGIN >= 300
