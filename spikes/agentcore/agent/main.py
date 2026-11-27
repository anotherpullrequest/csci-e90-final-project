"""Minimal Runtime agent: forwards the inbound user JWT to the Gateway and calls buy_listing."""
import json, os, urllib.request
from bedrock_agentcore.runtime import BedrockAgentCoreApp
app = BedrockAgentCoreApp()

@app.entrypoint
def invoke(payload, context):
    headers = getattr(context, "request_headers", None) or {}
    auth = headers.get("Authorization") or headers.get("authorization")
    info = {"header_keys": sorted(headers.keys()), "has_auth": bool(auth)}
    if not auth:
        return info
    req = urllib.request.Request(os.environ["GATEWAY_URL"], method="POST",
        data=json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                         "params": {"name": "Shop___buy_listing", "arguments": {"listing_id": payload.get("listing_id", "OK-9"), "price_cents": 1}}}).encode(),
        headers={"Authorization": auth, "Content-Type": "application/json", "Accept": "application/json, text/event-stream"})
    try:
        with urllib.request.urlopen(req) as r:
            info["gateway"] = r.read().decode()
    except urllib.error.HTTPError as e:
        info["gateway"] = f"{e.code} {e.read().decode()}"
    return info

if __name__ == "__main__":
    app.run()
