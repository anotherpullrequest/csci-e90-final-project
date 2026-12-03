"""Readable risk score for a decision row, computed at render time so rule changes re-score history."""
from pokemanager.gateway.rules import CONFIRM_RULES, kebab

AMOUNT_KEYS = ("price_cents", "ask_cents", "item_price_cents")
BIG_CENTS = 10000


def verdict(row: dict) -> str:
    """allow | deny | confirm | error | approved | declined."""
    d = row.get("decision") or "error"
    matched = row.get("rules_matched") or []
    if d == "deny" and matched and all(r in CONFIRM_RULES for r in matched):
        return "confirm"
    return d


def mismatches(row: dict) -> list[str]:
    raw, trusted = row.get("raw_inputs") or {}, row.get("trusted_facts") or {}
    # Compare as text: the interceptor normalises types ("1500" -> 1500), which is not tampering.
    return sorted(k for k in raw if k in trusted and str(raw[k]).strip() != str(trusted[k]).strip())


def _cents(v) -> int:
    try:
        return int(v or 0)
    except (TypeError, ValueError):
        return 0


def risk(row: dict) -> tuple[str, list[str]]:
    high, medium = [], []
    v = verdict(row)
    matched = row.get("rules_matched") or []
    if row.get("tool") == "admin_override":
        high.append("a person overrode a policy decision")
    if v == "deny":
        rules = [r for r in matched if r not in CONFIRM_RULES] or [row.get("rule_id")]
        high.append("denied by policy: " + ", ".join(kebab(r) for r in rules if r))
    if v == "error":
        high.append("the call errored")
    high += [f"agent {k} differs from trusted" for k in mismatches(row)]
    if v == "confirm":
        medium.append("needed the user's confirmation")
    if len(matched) > 1:
        medium.append(f"{len(matched)} rules matched")
    trusted = row.get("trusted_facts") or {}
    if v == "allow" and any(_cents(trusted.get(k)) > BIG_CENTS for k in AMOUNT_KEYS):
        medium.append("allowed action over $100")
    if high:
        return "high", high + medium
    if medium:
        return "medium", medium
    return "low", []
