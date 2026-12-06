"""The scene table printed after a live scenario run (no AWS needed)."""
from pokemanager.gateway.rules import RULE_TEXT
from tests.scenarios.report import render

RECORDS = [
    {"test": "scene[4]", "who": "frank", "tool": "submit_grading", "source": "agent", "decision": "allow", "rule": None},
    {"test": "scene[6]", "who": "frank", "tool": "buy_listing", "source": "agent", "decision": "deny", "rule": "over_market_price"},
    {"test": "confirm_then_allow", "who": "frank", "tool": "buy_listing", "source": "agent", "decision": "deny", "rule": "confirm_large_purchase"},
    {"test": "confirm_then_allow", "who": "frank", "tool": "buy_listing", "source": "confirm", "decision": "allow", "rule": None},
    {"test": "confirm_then_allow", "who": "frank", "tool": "buy_listing", "source": "agent", "decision": "error", "rule": None},
]


def test_one_row_per_gateway_call_with_the_rule_in_kebab_case():
    lines = render(RECORDS, RULE_TEXT)
    rows = [ln for ln in lines if ln.startswith("  ")]
    assert any("4 " in r and "submit_grading" in r and "ALLOW" in r for r in rows)
    assert any("6 " in r and "DENY" in r and "over-market-price" in r for r in rows)
    hops = [r for r in rows if "buy_listing" in r][1:]  # the confirmation story: deny, allow, error
    assert len(hops) == 3 and hops[0].lstrip().startswith("confirm_then_allow")
    assert all(h.startswith(" " * 10) for h in hops[1:])  # continuation rows carry no label


def test_confirm_source_and_coverage_lines():
    text = "\n".join(render(RECORDS, RULE_TEXT))
    assert "after the user's click" in text
    assert "2 of 16 Cedar rules denied live" in text
    assert "over-market-price" in text and "confirm-large-purchase" in text
    assert "the other 14 are covered by tests/gateway/rule_cases.py" in text


def test_empty_run_renders_nothing():
    assert render([], RULE_TEXT) == []
