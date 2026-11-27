"""Spike: identify sample cards with Claude vision via Converse + forced tool use."""
import json, sys, time
from pathlib import Path
import boto3
PROMPT = ("You are identifying a single English Pokemon TCG card from a photo. Read the printed card name at the top, "
          "the collector number printed at the bottom (for example '199/165' — copy it exactly, including leading zeros), "
          "and the set. If the set name is not printed, infer it from the set symbol or era if you can, otherwise say 'unknown'. "
          "variant is one of: regular, holo, reverse holo, full art, illustration rare, special illustration rare, gold, other. "
          "Call record_card once.")
TOOL = {"name": "record_card", "description": "Record the identified card.", "inputSchema": {"json": {
    "type": "object", "required": ["name", "set_name", "collector_number", "variant", "confidence"],
    "properties": {"name": {"type": "string"}, "set_name": {"type": "string"}, "collector_number": {"type": "string"},
                   "variant": {"type": "string"}, "confidence": {"type": "number", "minimum": 0, "maximum": 1}}}}}
EXPECTED = {"006": ("Charizard ex", "006/165"), "025": ("Pikachu", "025/165"), "151": ("Mew ex", "151/165"),
            "166": ("Bulbasaur", "166/165"), "199": ("Charizard ex", "199/165")}
br = boto3.client("bedrock-runtime", region_name="us-east-1")
for model in sys.argv[1:]:
    for p in sorted(Path("samples").glob("*.jpg")):
        n = p.stem.split("-")[1]
        t = time.time()
        r = br.converse(modelId=model, messages=[{"role": "user", "content": [
            {"image": {"format": "jpeg", "source": {"bytes": p.read_bytes()}}}, {"text": PROMPT}]}],
            toolConfig={"tools": [{"toolSpec": TOOL}], "toolChoice": {"tool": {"name": "record_card"}}},
            inferenceConfig={"maxTokens": 400})
        dt = time.time() - t
        out = next(b["toolUse"]["input"] for b in r["output"]["message"]["content"] if "toolUse" in b)
        ok = out["name"].lower() == EXPECTED[n][0].lower() and out["collector_number"].lstrip("0") == EXPECTED[n][1].lstrip("0")
        print(json.dumps({"model": model, "card": n, "ok": ok, "latency_s": round(dt, 2), "in_tokens": r["usage"]["inputTokens"], **out}))
