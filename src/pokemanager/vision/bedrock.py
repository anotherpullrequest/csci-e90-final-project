"""One structured-output helper: Converse with images and a single forced tool."""


class VisionError(RuntimeError):
    pass


def converse_tool(client, model_id: str, images: list[bytes], prompt: str, tool_name: str, schema: dict,
                  max_tokens: int = 1500) -> dict:
    content = [{"image": {"format": "jpeg", "source": {"bytes": img}}} for img in images]
    content.append({"text": prompt})
    resp = client.converse(
        modelId=model_id,
        messages=[{"role": "user", "content": content}],
        toolConfig={"tools": [{"toolSpec": {"name": tool_name, "description": f"Record the {tool_name} result.",
                                            "inputSchema": {"json": schema}}}],
                    "toolChoice": {"tool": {"name": tool_name}}},
        inferenceConfig={"maxTokens": max_tokens},
    )
    for block in resp.get("output", {}).get("message", {}).get("content", []):
        tool_use = block.get("toolUse")
        if tool_use and tool_use.get("name") == tool_name:
            return tool_use.get("input") or {}
    raise VisionError(f"model returned no {tool_name} tool call")
