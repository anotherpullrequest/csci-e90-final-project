"""Gateway interceptor Lambda, configured for both phases.

REQUEST: verify the user's JWT, rewrite tool arguments with trusted facts (Cedar evaluates these).
RESPONSE: work out allow/deny/error, record a decision row, create a pending confirmation when needed.
"""
import json
import os
import re
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable

from pokemanager.gateway.facts import AGENT_INPUTS, load_facts
from pokemanager.gateway.jwt_verify import role_from_claims, verify_access_token
from pokemanager.gateway.rules import CONFIRM_RULES, rules_matched

DENY_RE = re.compile(r"denied due to ([^\]]+)\]")
POLICY_RE = re.compile(r"([a-z0-9_]+)-[a-z0-9]+")


def denied_names(message: str) -> list[str]:
    """Policy names in a Gateway deny message (one or several, "name-<id>, name-<id>")."""
    m = DENY_RE.search(message or "")
    return [p for p in POLICY_RE.findall(m.group(1))] if m else []
CONFIRM_AMOUNT = {"buy_listing": "price_cents", "list_for_sale": "ask_cents"}
TRUSTED_KEYS_DROP = {"user_role"}


@dataclass
class Ctx:
    repos: Any
    region: str
    pool: str
    client: str
    jwks: dict | None = None
    now: Callable[[], int] = lambda: int(time.time())


_CTX: Ctx | None = None


def _context() -> Ctx:
    global _CTX
    if _CTX is None:
        import boto3

        from pokemanager.repos.tables import TABLE_SPECS, build_repos
        names = {n: os.environ[f"TABLE_{n.upper()}"] for n in TABLE_SPECS if f"TABLE_{n.upper()}" in os.environ}
        region = os.environ.get("REGION") or os.environ.get("AWS_REGION", "us-east-1")
        _CTX = Ctx(build_repos(boto3.resource("dynamodb", region_name=region), names), region,
                   os.environ["COGNITO_USER_POOL_ID"], os.environ["COGNITO_CLIENT_ID"])
    return _CTX


def _header(headers: dict | None, name: str) -> str | None:
    for k, v in (headers or {}).items():
        if k.lower() == name.lower():
            return v
    return None


def _identity(ctx: Ctx, headers) -> tuple[str, str]:
    auth = _header(headers, "Authorization") or ""
    token = auth.split(" ", 1)[1] if auth.lower().startswith("bearer ") else auth
    try:
        claims = verify_access_token(token, region=ctx.region, user_pool_id=ctx.pool, client_id=ctx.client,
                                     jwks=ctx.jwks)
    except PermissionError:
        return "anonymous", "none"
    return claims["sub"], role_from_claims(claims)


def _tool(name: str) -> str:
    return name.split("___", 1)[1] if "___" in name else name


def _call_key(headers, rpc_id) -> str:
    return f"{_header(headers, 'X-Pm-Session') or 'none'}#{rpc_id}"


def _as_dict(body):
    if isinstance(body, dict):
        return body
    if isinstance(body, (str, bytes)):
        try:
            d = json.loads(body)
            return d if isinstance(d, dict) else None
        except ValueError:
            return None
    return None


def parse_decision(body) -> tuple[str, str | None]:
    d = _as_dict(body)
    if d is None:
        return "error", None
    if "error" in d:
        names = denied_names(str((d.get("error") or {}).get("message", "")))
        return ("deny", names[0]) if names else ("error", None)
    result = d.get("result") or {}
    return ("error", None) if result.get("isError") else ("allow", None)


def denied_rules(body) -> list[str]:
    d = _as_dict(body) or {}
    return denied_names(str((d.get("error") or {}).get("message", ""))) if "error" in d else []


def _request(ctx: Ctx, req: dict) -> dict:
    body = req.get("body") or {}
    print(json.dumps({"phase": "request", "keys": sorted(req), "header_names": sorted((req.get("headers") or {})),
                      "body_type": type(body).__name__}))
    if body.get("method") == "tools/call":
        headers = req.get("headers")
        sub, role = _identity(ctx, headers)
        params = body.setdefault("params", {})
        tool = _tool(params.get("name", ""))
        raw = params.get("arguments") or {}
        now = ctx.now()
        today = datetime.fromtimestamp(now, timezone.utc).date()
        rewritten = load_facts(tool, raw, sub, role, ctx.repos, today, now)
        params["arguments"] = rewritten
        ctx.repos.decisions.stash(_call_key(headers, body.get("id")), {
            # Normalized inputs (as load_facts saw them), so a confirmation's key matches what consume() builds.
            "user_sub": sub, "tool": tool, "facts": rewritten,
            "agent_inputs": {k: rewritten[k] for k in AGENT_INPUTS.get(tool, ()) if k in rewritten},
            # What the agent sent for its own inputs and for any trusted field it tried to set (forgery evidence).
            "raw_inputs": {k: raw[k] for k in raw if k in AGENT_INPUTS.get(tool, ()) or k in rewritten},
            "t0": time.time()}, now)
    return {"interceptorOutputVersion": "1.0", "mcp": {"transformedGatewayRequest": {"body": body}}}


def _response(ctx: Ctx, req: dict, resp: dict) -> dict:
    body = resp.get("body")
    out_body = body
    reqbody = req.get("body") or {}
    if reqbody.get("method") == "tools/call":
        headers = req.get("headers")
        stash = ctx.repos.decisions.pop_stash(_call_key(headers, reqbody.get("id"))) or {}
        facts = stash.get("facts") or {}
        tool = stash.get("tool") or _tool((reqbody.get("params") or {}).get("name", ""))
        sub = stash.get("user_sub") or _identity(ctx, headers)[0]
        decision, rule = parse_decision(body)
        matched = rules_matched(tool, facts) if facts else []
        confirmation_id = facts.get("confirmation_id")
        now = ctx.now()
        if decision == "deny" and matched and all(r in CONFIRM_RULES for r in matched) and tool in CONFIRM_AMOUNT:
            amount = int(facts.get(CONFIRM_AMOUNT[tool], 0))
            cid = ctx.repos.pending_confirmations.create(sub, tool, stash.get("agent_inputs") or {}, amount, now)
            d = dict(_as_dict(body))
            d["error"] = {**d["error"], "message": f"{d['error'].get('message', '')} [confirm:{cid}:{amount}]"}
            out_body = d
        source = "confirm" if confirmation_id else ("button" if _header(headers, "X-Pm-Source") == "button"
                                                    else "agent")
        trusted = {k: v for k, v in facts.items() if k not in TRUSTED_KEYS_DROP}
        row = {"user_sub": sub, "session_id": _header(headers, "X-Pm-Session") or "none", "ts": now,
               "call_id": str(reqbody.get("id")), "tool": tool, "decision": decision, "rule_id": rule,
               "rules_matched": matched, "rules_denied": denied_rules(body), "trusted_facts": trusted, "agent_inputs": stash.get("agent_inputs") or {},
               "raw_inputs": stash.get("raw_inputs") or {},
               "latency_ms": int((time.time() - stash["t0"]) * 1000) if "t0" in stash else None,
               "trace_id": _header(headers, "X-Amzn-Trace-Id"), "source": source, "severity": "normal"}
        ctx.repos.decisions.record(row)
        print(json.dumps({"decision": row}, default=str))
    return {"interceptorOutputVersion": "1.0", "mcp": {"transformedGatewayResponse": {
        "statusCode": resp.get("statusCode", 200), "body": out_body}}}


def handler(event, context):
    ctx = _context()
    mcp = event.get("mcp") or {}
    req = mcp.get("gatewayRequest") or {}
    if mcp.get("gatewayResponse") is not None:
        return _response(ctx, req, mcp["gatewayResponse"])
    return _request(ctx, req)
