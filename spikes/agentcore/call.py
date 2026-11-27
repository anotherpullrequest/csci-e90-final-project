"""Call the spike gateway: python call.py list | call <price_cents> [tool]"""
import json, sys
from pathlib import Path
import boto3, urllib.request
S = json.loads((Path(__file__).parent / "state.json").read_text())
def token():
    r = boto3.client("cognito-idp", region_name="us-east-1").initiate_auth(
        ClientId=S["client_id"], AuthFlow="USER_PASSWORD_AUTH",
        AuthParameters={"USERNAME": "spike-user", "PASSWORD": S["password"]})
    return r["AuthenticationResult"]["AccessToken"]
def rpc(method, params, tok):
    req = urllib.request.Request(S["gateway_url"], method="POST",
        data=json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode(),
        headers={"Authorization": f"Bearer {tok}", "Content-Type": "application/json", "Accept": "application/json, text/event-stream"})
    try:
        with urllib.request.urlopen(req) as r: return r.status, r.read().decode()
    except urllib.error.HTTPError as e: return e.code, e.read().decode()
if __name__ == "__main__":
    tok = token()
    if sys.argv[1] == "list": print(*rpc("tools/list", {}, tok))
    else: print(*rpc("tools/call", {"name": "Shop___buy_listing", "arguments": {"listing_id": sys.argv[3] if len(sys.argv) > 3 else "L-1", "price_cents": int(sys.argv[2])}}, tok))
