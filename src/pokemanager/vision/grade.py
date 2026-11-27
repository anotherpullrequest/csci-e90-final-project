"""Estimate a card's grade from front and back photos. The model scores; code normalizes."""
import json

from pokemanager.models import GradeEstimate, SubScore
from pokemanager.vision.bedrock import VisionError, converse_tool

SUB = {"type": "object", "required": ["score", "note"],
       "properties": {"score": {"type": "number", "minimum": 1, "maximum": 10}, "note": {"type": "string"}}}
SCHEMA = {
    "type": "object",
    "required": ["centering_lr", "centering_tb", "centering", "corners", "edges", "surface",
                 "grade_probabilities", "confidence"],
    "properties": {
        "centering_lr": {"type": "string", "description": "front left/right border ratio, e.g. 55/45"},
        "centering_tb": {"type": "string", "description": "front top/bottom border ratio, e.g. 60/40"},
        "centering": SUB, "corners": SUB, "edges": SUB, "surface": SUB,
        "grade_probabilities": {"type": "object", "description": "PSA grade '1'..'10' -> probability",
                                "additionalProperties": {"type": "number"}},
        "confidence": {"type": "number", "minimum": 0, "maximum": 1},
    },
}
PROMPT = (
    "The first image is the FRONT and the second is the BACK of one Pokemon card. Act as a careful pre-grader. "
    "Using the grading standards below, measure centering (border ratios), and score corners, edges and surface "
    "from 1 to 10 with a short note each. Then give a probability for each PSA grade you think is plausible "
    "(keys '1' to '10'). Photos hide fine surface wear, so be conservative. Call record_grade once.\n\n"
    "Grading standards:\n{guide}"
)


def grade_range(probs: dict[int, float], coverage: float = 0.8) -> tuple[int, int]:
    taken, total = [], 0.0
    for grade, p in sorted(probs.items(), key=lambda kv: (kv[1], kv[0]), reverse=True):
        taken.append(grade)
        total += p
        if total >= coverage - 1e-9:
            break
    return min(taken), max(taken)


def _maybe_json(raw):
    if isinstance(raw, str):
        try:
            return json.loads(raw)
        except ValueError as e:
            raise VisionError("record_grade field is not valid JSON") from e
    return raw


def _sub(raw) -> SubScore:
    raw = _maybe_json(raw)
    try:
        return SubScore(float(raw["score"]), str(raw.get("note", "")))
    except (KeyError, TypeError, ValueError) as e:
        raise VisionError("record_grade sub-score malformed") from e


def _normalize(raw) -> dict[int, float]:
    raw = _maybe_json(raw)
    if not isinstance(raw, dict):
        raise VisionError("record_grade grade_probabilities is not an object")
    clean = {}
    for k, v in raw.items():
        try:
            g, p = int(k), float(v)
        except (TypeError, ValueError):
            continue
        if 1 <= g <= 10 and p > 0:
            clean[g] = p
    total = sum(clean.values())
    if total <= 0:
        raise VisionError("record_grade has no usable grade probabilities")
    return {g: p / total for g, p in clean.items()}


def grade_card(front_jpeg: bytes, back_jpeg: bytes, guide: str, client, model_id: str) -> GradeEstimate:
    out = converse_tool(client, model_id, [front_jpeg, back_jpeg], PROMPT.format(guide=guide), "record_grade", SCHEMA)
    probs = _normalize(out.get("grade_probabilities"))
    low, high = grade_range(probs)
    try:
        confidence = min(1.0, max(0.0, float(out.get("confidence", 0.5))))
    except (TypeError, ValueError):
        confidence = 0.5
    return GradeEstimate(
        centering_lr=str(out.get("centering_lr", "")), centering_tb=str(out.get("centering_tb", "")),
        centering=_sub(out.get("centering")), corners=_sub(out.get("corners")),
        edges=_sub(out.get("edges")), surface=_sub(out.get("surface")),
        grade_probabilities=probs, grade_low=low, grade_high=high, confidence=confidence,
    )
