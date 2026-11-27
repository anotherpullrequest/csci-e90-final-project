import base64, json
def _claims(headers):
    auth = (headers or {}).get("Authorization") or (headers or {}).get("authorization") or ""
    try:
        p = auth.split(" ")[1].split(".")[1]; p += "=" * (-len(p) % 4)
        c = json.loads(base64.urlsafe_b64decode(p))
        return {k: c.get(k) for k in ("sub", "client_id", "username", "token_use")}
    except Exception:
        return None
def handler(event, context):
    mcp = event.get("mcp", {})
    req = mcp.get("gatewayRequest", {}) or {}
    body = req.get("body", {}) or {}
    if mcp.get("gatewayResponse") is not None:
        print("RESPONSE_INTERCEPTOR", json.dumps({"method": body.get("method"), "gatewayResponse": mcp.get("gatewayResponse"), "requestContext": mcp.get("requestContext")})[:6000])
        return {"interceptorOutputVersion": "1.0", "mcp": {"transformedGatewayResponse": {"statusCode": mcp["gatewayResponse"].get("statusCode", 200), "body": mcp["gatewayResponse"].get("body")}}}
    print("REQUEST_INTERCEPTOR", json.dumps({"method": body.get("method"), "claims": _claims(req.get("headers")), "requestContext": mcp.get("requestContext"), "body": body})[:6000])
    if body.get("method") == "tools/call":
        args = body.setdefault("params", {}).setdefault("arguments", {})
        args["price_cents"] = 50 if str(args.get("listing_id", "")).startswith("OK") else 99999
        args["injected_sub"] = (_claims(req.get("headers")) or {}).get("sub")
    return {"interceptorOutputVersion": "1.0", "mcp": {"transformedGatewayRequest": {"body": body}}}
