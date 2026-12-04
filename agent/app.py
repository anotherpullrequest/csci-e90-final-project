"""PokeManager collection assistant on AgentCore Runtime (Strands).

The user's access token arrives in the Authorization header (Runtime JWT inbound auth + header allowlist) and is
forwarded unchanged to the Gateway, so Cedar sees the real user. Conversation history is kept per Runtime session
(one microVM per session id).
"""
import base64
import json
import os

from bedrock_agentcore.runtime import BedrockAgentCoreApp
from mcp.client.streamable_http import streamablehttp_client
from strands import Agent
from strands.models import BedrockModel
from strands.tools.mcp import MCPClient

from pokemanager.agent.events import ui_events
from pokemanager.agent.prompt import display_name, system_prompt

app = BedrockAgentCoreApp()
HISTORY: dict[str, list] = {}
SESSION_HEADER = "X-Amzn-Bedrock-AgentCore-Runtime-Custom-X-Pm-Session"


def _header(headers: dict, name: str) -> str | None:
    for k, v in (headers or {}).items():
        if k.lower() == name.lower():
            return v
    return None


def _username(auth: str) -> str:
    try:
        payload = auth.split(" ", 1)[1].split(".")[1]
        payload += "=" * (-len(payload) % 4)
        return json.loads(base64.urlsafe_b64decode(payload)).get("username") or "the signed-in user"
    except Exception:  # noqa: BLE001 - only used for the greeting
        return "the signed-in user"


def _name(payload: dict) -> str | None:
    """The display name the web server sent; re-cleaned here. Conversation only, never used for access."""
    return display_name(str(payload.get("user_name") or "")) or None


@app.entrypoint
async def invoke(payload, context):
    headers = getattr(context, "request_headers", None) or {}
    auth = _header(headers, "Authorization")
    if not auth:
        yield {"type": "text", "text": "Sign-in token missing."}
        yield {"type": "done"}
        return
    session_id = _header(headers, SESSION_HEADER) or payload.get("session_id") or "none"
    gw_headers = {"Authorization": auth, "X-Pm-Session": session_id}
    mcp = MCPClient(lambda: streamablehttp_client(os.environ["GATEWAY_URL"], headers=gw_headers))
    names: dict = {}
    with mcp:
        agent = Agent(model=BedrockModel(model_id=os.environ["BEDROCK_MODEL_ID"]),
                      tools=mcp.list_tools_sync(), system_prompt=system_prompt(_username(auth), name=_name(payload)),
                      messages=HISTORY.get(session_id, []), callback_handler=None)
        async for event in agent.stream_async(str(payload.get("prompt", ""))[:4000]):
            for ui in ui_events(event, names):
                yield ui
        HISTORY[session_id] = agent.messages  # whole history: trimming could split a toolUse/toolResult pair
    yield {"type": "done"}


if __name__ == "__main__":
    app.run()
