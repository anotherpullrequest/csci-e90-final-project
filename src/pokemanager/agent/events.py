"""Turn Strands stream events into small UI events for the chat panel (no heavy imports: runs in the agent image)."""
import json
import re

DENY_RE = re.compile(r"denied due to ([^\]]+)\]")
POLICY_RE = re.compile(r"([a-z0-9_]+)-[a-z0-9]+")


def denied_names(message: str) -> list[str]:
    """Policy names in a Gateway deny message (one or several, "name-<id>, name-<id>")."""
    m = DENY_RE.search(message or "")
    return [p for p in POLICY_RE.findall(m.group(1))] if m else []
CONFIRM_RE = re.compile(r"\[confirm:([0-9a-f-]+):(\d+)\]")


def _tool_status(status: str, text: str) -> tuple[str, str | None, list | None]:
    names, c = denied_names(text), CONFIRM_RE.search(text)
    confirm = [c.group(1), int(c.group(2))] if c else None
    if names:
        return "deny", names[0], confirm
    if status == "error":
        return "error", None, None
    try:
        data = json.loads(text)
        if isinstance(data, dict) and data.get("ok") is False:
            return "error", None, None
    except ValueError:
        pass
    return "allow", None, None


def ui_events(event: dict, tool_names: dict | None = None) -> list[dict]:
    tool_names = {} if tool_names is None else tool_names
    if isinstance(event.get("data"), str) and event["data"]:
        return [{"type": "text", "text": event["data"]}]
    msg = event.get("message")
    out = []
    if isinstance(msg, dict):
        for block in msg.get("content") or []:
            if "toolUse" in block:
                tool_names[block["toolUse"]["toolUseId"]] = block["toolUse"].get("name", "")
            elif "toolResult" in block:
                tr = block["toolResult"]
                text = "".join(c.get("text", "") for c in tr.get("content") or [] if isinstance(c, dict))
                full = tool_names.get(tr.get("toolUseId"), "")
                status, rule, confirm = _tool_status(tr.get("status", ""), text)
                out.append({"type": "tool", "tool": full.split("___", 1)[-1], "status": status, "rule": rule,
                            "confirm": confirm})
    return out
