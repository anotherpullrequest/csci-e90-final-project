"""Stream a chat turn from AgentCore Runtime, calling it with the user's own access token."""
import json
import urllib.parse
from typing import AsyncIterator

import httpx
from fastapi import Request


class RuntimeClient:
    def __init__(self, region: str, runtime_arn: str, http: httpx.AsyncClient):
        arn = urllib.parse.quote(runtime_arn, safe="")
        self.url = f"https://bedrock-agentcore.{region}.amazonaws.com/runtimes/{arn}/invocations?qualifier=DEFAULT"
        self.http = http

    async def stream(self, token: str, session_id: str, message: str,
                     name: str | None = None) -> AsyncIterator[dict]:
        headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json",
                   "Accept": "text/event-stream", "X-Amzn-Bedrock-AgentCore-Runtime-Session-Id": session_id,
                   "X-Amzn-Bedrock-AgentCore-Runtime-Custom-X-Pm-Session": session_id}
        async with self.http.stream("POST", self.url, json={"prompt": message, "session_id": session_id,
                                                          "user_name": name or ""},
                                    headers=headers, timeout=httpx.Timeout(120, connect=10)) as r:
            if r.status_code >= 400:
                raise RuntimeError(f"runtime HTTP {r.status_code}")
            async for line in r.aiter_lines():
                if not line.startswith("data:"):
                    continue
                try:
                    event = json.loads(line[5:].strip())
                except ValueError:
                    continue
                if isinstance(event, str):  # some runtimes double-encode
                    try:
                        event = json.loads(event)
                    except ValueError:
                        event = {"type": "text", "text": event}
                if isinstance(event, dict):
                    yield event


def get_runtime(request: Request) -> RuntimeClient:
    app = request.app
    if getattr(app.state, "runtime", None) is None:
        s = app.state.settings
        app.state.runtime = RuntimeClient(s.region, s.runtime_arn or "", httpx.AsyncClient())
    return app.state.runtime
