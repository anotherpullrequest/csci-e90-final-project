"""Render the scene table shown after a live scenario run: one line per Gateway call, then rule coverage."""
from pokemanager.gateway.rules import kebab

SOURCE_NOTE = {"confirm": "after the user's click"}
WIDTHS = (22, 6, 16, 8)


def _label(test: str) -> str:
    return test[len("scene["):-1] if test.startswith("scene[") else test


def render(records: list[dict], rule_text: dict[str, str]) -> list[str]:
    if not records:
        return []
    w_test, w_who, w_tool, w_dec = WIDTHS
    lines = [f"  {'scene':<{w_test}} {'who':<{w_who}} {'tool':<{w_tool}} {'decision':<{w_dec}} rule"]
    last = None
    for r in records:
        label = _label(r["test"]) if r["test"] != last else ""
        last = r["test"]
        decision = r["decision"].upper()
        rule = kebab(r["rule"]) if r["rule"] else ""
        note = SOURCE_NOTE.get(r["source"], "")
        tail = " · ".join(x for x in (rule, note) if x)
        lines.append(f"  {label:<{w_test}} {r['who']:<{w_who}} {r['tool']:<{w_tool}} {decision:<{w_dec}} {tail}".rstrip())
    live = sorted({r["rule"] for r in records if r["decision"] == "deny" and r["rule"]})
    rest = sorted(set(rule_text) - set(live))
    lines.append("")
    lines.append(f"  {len(live)} of {len(rule_text)} Cedar rules denied live: " + ", ".join(kebab(x) for x in live))
    if rest:
        lines.append(f"  the other {len(rest)} are covered by tests/gateway/rule_cases.py: " + ", ".join(kebab(x) for x in rest))
    return lines
