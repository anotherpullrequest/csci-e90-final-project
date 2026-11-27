"""Identify a card from its front photo (prompt wording from the Task 2 spike)."""
from pokemanager.models import IdentifyResult
from pokemanager.vision.bedrock import VisionError, converse_tool

PROMPT = (
    "You are identifying a single English Pokemon TCG card from a photo. Read the printed card name at the top, "
    "the collector number printed at the bottom (for example '199/165' — copy it exactly, including leading zeros), "
    "and the set. If the set name is not printed, infer it from the set symbol or era if you can, otherwise say "
    "'unknown'. variant is one of: regular, holo, reverse holo, full art, illustration rare, special illustration "
    "rare, gold, other. Call record_card once."
)
FIELDS = ["name", "set_name", "collector_number", "variant", "confidence"]
SCHEMA = {
    "type": "object",
    "required": FIELDS,
    "properties": {
        "name": {"type": "string"},
        "set_name": {"type": "string"},
        "collector_number": {"type": "string"},
        "variant": {"type": "string"},
        "confidence": {"type": "number", "minimum": 0, "maximum": 1},
    },
}


def identify_card(front_jpeg: bytes, client, model_id: str) -> IdentifyResult:
    out = converse_tool(client, model_id, [front_jpeg], PROMPT, "record_card", SCHEMA, max_tokens=400)
    missing = [f for f in FIELDS if f not in out]
    if missing:
        raise VisionError(f"record_card missing fields: {', '.join(missing)}")
    try:
        confidence = min(1.0, max(0.0, float(out["confidence"])))
    except (TypeError, ValueError) as e:
        raise VisionError("record_card confidence is not a number") from e
    return IdentifyResult(str(out["name"]), str(out["set_name"]), str(out["collector_number"]),
                          str(out["variant"]), confidence)
