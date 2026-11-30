"""Call Gateway tools directly with the user's token (Confirm clicks, grading and return buttons)."""
import json
import re
import secrets
from dataclasses import dataclass, field

import httpx
from fastapi import Request

from pokemanager.gateway.rules import TOOLS

DENY_RE = re.compile(r"denied due to ([^\]]+)\]")
POLICY_RE = re.compile(r"([a-z0-9_]+)-[a-z0-9]+")


def denied_names(message: str) -> list[str]:
    """Policy names in a Gateway deny message (one or several, "name-<id>, name-<id>")."""
    m = DENY_RE.search(message or "")
    return [p for p in POLICY_RE.findall(m.group(1))] if m else []
CONFIRM_RE = re.compile(r"\[confirm:([0-9a-f-]+):(\d+)\]")


@dataclass(frozen=True)
class ToolOutcome:
    decision: str  # allow | deny | error
    rule: str | None
    result: dict | None
    message: str
    confirmation: tuple[str, int] | None = None
    rules: list[str] = field(default_factory=list)  # every policy the Gateway named


def parse_tool_response(body) -> ToolOutcome:
    """Turn a JSON-RPC tools/call response (dict or text) into an outcome."""
    if isinstance(body, (str, bytes)):
        try:
            body = json.loads(body)
        except ValueError:
            return ToolOutcome("error", None, None, "unreadable response")
    if not isinstance(body, dict):
        return ToolOutcome("error", None, None, "unreadable response")
    if "error" in body:
        msg = str((body.get("error") or {}).get("message", ""))
        names, c = denied_names(msg), CONFIRM_RE.search(msg)
        conf = (c.group(1), int(c.group(2))) if c else None
        return ToolOutcome("deny", names[0], None, msg, conf, names) if names else ToolOutcome("error", None, None, msg)
    result = body.get("result") or {}
    text = "".join(c.get("text", "") for c in result.get("content", []) if c.get("type") == "text")
    try:
        data = json.loads(text) if text else (result.get("structuredContent") or {})
    except ValueError:
        data = {"text": text}
    if result.get("isError") or (isinstance(data, dict) and data.get("ok") is False):
        return ToolOutcome("error", None, data if isinstance(data, dict) else None,
                           str(data.get("error") if isinstance(data, dict) else text))
    return ToolOutcome("allow", None, data if isinstance(data, dict) else {"value": data}, "")


class GatewayClient:
    def __init__(self, url: str, http: httpx.AsyncClient):
        self.url, self.http = url, http

    async def call_tool(self, token: str, session_id: str, tool: str, args: dict, source: str) -> ToolOutcome:
        body = {"jsonrpc": "2.0", "id": secrets.randbelow(2**31), "method": "tools/call",
                "params": {"name": f"{TOOLS[tool]}___{tool}", "arguments": args}}
        headers = {"Authorization": f"Bearer {token}", "X-Pm-Session": session_id, "X-Pm-Source": source,
                   "Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
        try:
            r = await self.http.post(self.url, json=body, headers=headers, timeout=30)
        except httpx.HTTPError as e:
            return ToolOutcome("error", None, None, f"gateway unreachable: {type(e).__name__}")
        if r.status_code >= 400:
            return ToolOutcome("error", None, None, f"gateway HTTP {r.status_code}")
        if r.headers.get("content-type", "").startswith("text/event-stream"):
            datas = [line[5:].strip() for line in r.text.splitlines() if line.startswith("data:")]
            return parse_tool_response(datas[-1] if datas else "")
        return parse_tool_response(r.text)


def get_gateway(request: Request) -> GatewayClient:
    app = request.app
    if getattr(app.state, "gateway", None) is None:
        app.state.gateway = GatewayClient(app.state.settings.gateway_url or "", httpx.AsyncClient())
    return app.state.gateway
