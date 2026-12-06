"""The Live tab's transaction history: one user's uploads and Gateway decisions, newest first, each with a
plain "what it did" sentence and the replay steps that light its lane."""
import copy

from pokemanager.gateway.rules import RULE_TEXT, kebab
from pokemanager.models import CatalogCard, Upload
from pokemanager.web.app import money
from pokemanager.web.routes_chat import TOOL_LABELS

IN_FLIGHT = ("uploaded", "identifying", "grading")
AMOUNT_KEYS = ("price_cents", "ask_cents", "item_price_cents", "refund_cents")
ID_KEYS = ("listing_id", "item_id", "order_id")
STAGGER = 300

# Replay steps: [ms, {node: class}, log text]. The same hops the live page lights, on fixed timers.
_PHOTO_HEAD = [
    [0, {"browser": "on"}, "POST /uploads"],
    [150, {"cloudfront": "on"}, ""], [300, {"alb": "on"}, ""],
    [450, {"web": "on"}, "FastAPI creates the upload row and issues 3 presigned S3 POSTs"],
    [900, {"cloudfront": "done", "alb": "done", "web": "done", "s3": "on"}, "front.jpg, back.jpg, manifest.json → S3, straight from the browser"],
    [1500, {"browser": "done", "s3": "done", "eventbridge": "est"}, "S3 object-created event (est.)"],
    [1800, {"stepfn": "est"}, "Step Functions ProcessCard starts (est.)"],
    [2400, {"eventbridge": "done", "stepfn": "done", "identify": "on", "claude": "on"}, "status = identifying · Claude vision reads the front photo"],
]
_PHOTO_GRADE = [
    [5400, {"identify": "done", "grade": "on", "kb": "on", "claude": "on"}, "status = grading · Knowledge Base standards + Claude vision on front and back"],
]
PHOTO_STEPS: dict[str, list] = {
    "ready": _PHOTO_HEAD + _PHOTO_GRADE + [
        [8400, {"grade": "done", "kb": "done", "claude": "done", "ddb": "on"}, "status = ready"],
        [8900, {"web": "on"}, "status poll returns ready"],
        [9200, {"web": "done", "browser": "on"}, "Browser shows the match"]],
    "confirmed": _PHOTO_HEAD + _PHOTO_GRADE + [
        [8400, {"grade": "done", "kb": "done", "claude": "done", "ddb": "on"}, "status = ready"],
        [8900, {"web": "on", "browser": "on"}, "Confirm clicked"],
        [9300, {"ddb": "on"}, "status = confirmed · inventory row written"],
        [9600, {"web": "done", "browser": "on"}, "Added to the collection"]],
    "failed": _PHOTO_HEAD + [
        [5400, {"identify": "done", "claude": "done", "ddb": "deny"}, "status = failed · DENY no catalog match"],
        [5900, {"web": "on", "browser": "on"}, "Browser offers a catalog search"]],
}
_GW_HEAD = [
    [0, {"g-browser": "on"}, "chat message sent"],
    [250, {"g-web": "on"}, ""],
    [500, {"runtime": "on"}, "AgentCore Runtime · Strands assistant"],
    [900, {"g-claude": "on"}, "Claude reasons → tool call"],
    [2100, {"g-claude": "done", "req": "est"}, "Request interceptor loads the trusted facts (est.)"],
    [2400, {"g-ddb": "est"}, "price · owner · budget · confirmation from DynamoDB (est.)"],
]
GATEWAY_STEPS: dict[str, list] = {
    "allow": _GW_HEAD + [
        [3000, {"req": "done", "g-ddb": "done", "cedar": "allow"}, "ALLOW · logged"],
        [3400, {"tool": "on"}, "tool runs"],
        [3800, {"g-ddb": "on"}, "DynamoDB written"],
        [4200, {"tool": "done", "g-ddb": "done", "resp": "on"}, "Response interceptor records the decision"],
        [4500, {"decisions": "allow"}, "decisions table ← allow row"],
        [4900, {"resp": "done", "runtime": "on"}, ""],
        [5200, {"runtime": "done", "g-web": "done", "g-browser": "on"}, "chat shows the result"]],
    "deny": _GW_HEAD + [
        [3000, {"req": "done", "g-ddb": "done", "cedar": "deny"}, "DENY · logged"],
        [3500, {"resp": "on"}, "Response interceptor records the decision"],
        [3800, {"decisions": "deny"}, "decisions table ← deny row (the admin feed sees it)"],
        [4300, {"resp": "done", "runtime": "on"}, ""],
        [4600, {"runtime": "done", "g-web": "done", "g-browser": "on"}, "chat shows the denial"]],
    "error": _GW_HEAD + [
        [3000, {"req": "done", "g-ddb": "done", "cedar": "deny"}, "the tool call didn't work"],
        [3500, {"resp": "on"}, "Response interceptor records the error"],
        [3800, {"decisions": "deny"}, "decisions table ← error row"],
        [4300, {"resp": "done", "runtime": "done", "g-web": "done", "g-browser": "on"}, "chat shows the error"]],
}


def replay_steps(lane: str, outcome: str) -> list[list]:
    table = PHOTO_STEPS if lane == "photo" else GATEWAY_STEPS
    return copy.deepcopy(table[outcome])


def _amount(d: dict) -> int | None:
    for k in AMOUNT_KEYS:
        if d.get(k) is not None:
            return int(d[k])
    return None


def describe_upload(u: Upload, card: CatalogCard | None, graded) -> str:
    if u.status in IN_FLIGHT:
        return "Processing…"
    if u.status == "failed":
        return "Could not match the photos" + (f" · {u.error}" if u.error else "")
    if card is None:
        return "Could not match the photos"
    if u.status == "confirmed":
        return f"Added to the collection as {card.name}"
    out = f"Identified as {card.name} · {card.set_name} #{card.local_id}"
    if graded:
        est, result = graded
        out += f" · est. PSA {est.grade_low}–{est.grade_high}"
        if result is not None:
            out += f" · worth grading: {'yes' if result.worth_it else 'no'}"
    return out


def describe_decision(row: dict) -> str:
    tool, decision = row.get("tool", ""), row.get("decision", "")
    if tool == "admin_override":
        out = f"An admin {decision} your return exception"
        amount = _amount(row)
        return out + (f" · refund {money(amount)}" if amount is not None else "")
    label = TOOL_LABELS.get(tool, tool)
    amount = _amount(row.get("trusted_facts") or {})
    with_amount = f"{label} {money(amount)}" if amount is not None else label
    if decision == "allow":
        return (f"You confirmed · {with_amount}" if row.get("source") == "confirm" else with_amount) + " · allowed"
    if decision == "deny":
        rule = row.get("rule_id") or ""
        text = RULE_TEXT.get(rule, "")
        return f"Denied by {kebab(rule)}" + (f" · {text}" if text else "")
    return f"{label} · didn't work"


def _upload_row(u: Upload, repos) -> dict:
    card_id = u.best_card_id
    if u.status == "confirmed":  # Confirm may have picked an alternative or a hand-searched card
        item = repos.inventory.get(u.user_sub, u.upload_id)
        card_id = item.card_id if item else card_id
    card = repos.catalog.get(card_id) if card_id else None
    graded = repos.grading.get(u.user_sub, u.upload_id) if u.status in ("ready", "confirmed") else None
    in_flight = u.status in IN_FLIGHT
    return {"id": u.upload_id, "lane": "photo", "kind": "Upload",
            "title": f"{card.name} · {card.set_name} {card.local_id}/{card.set_card_count}" if card else "unmatched photo",
            "outcome": u.status, "pill": "run" if in_flight else ("deny" if u.status == "failed" else "ok"),
            "did": describe_upload(u, card, graded), "at": u.created_at or 0,
            "steps": None if in_flight else replay_steps("photo", u.status)}


def _decision_row(r: dict) -> dict:
    tool, decision = r.get("tool", ""), r.get("decision", "")
    base = {"id": r["sk"], "lane": "gateway", "at": int(r["ts"]), "did": describe_decision(r)}
    if tool == "admin_override":
        return {**base, "kind": "Admin review", "title": "Return exception", "outcome": decision.upper(),
                "pill": "muted", "steps": None}
    facts = r.get("trusted_facts") or {}
    parts = [str(facts[k]) for k in ID_KEYS if facts.get(k)]
    amount = _amount(facts)
    if amount is not None:
        parts.append(money(amount))
    kind = TOOL_LABELS.get(tool, tool)
    outcome = decision if decision in ("allow", "deny") else "error"
    return {**base, "kind": kind, "title": " · ".join(parts) or kind, "outcome": outcome.upper(),
            "pill": outcome, "steps": replay_steps("gateway", outcome)}


def history_rows(repos, user_sub: str, limit: int = 30) -> list[dict]:
    rows = [_upload_row(u, repos) for u in repos.uploads.list(user_sub)]
    rows += [_decision_row(r) for r in repos.decisions.recent(user_sub, limit)]
    return sorted(rows, key=lambda r: r["at"], reverse=True)[:limit]
