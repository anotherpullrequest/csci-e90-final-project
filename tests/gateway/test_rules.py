import pytest

from pokemanager.gateway.rules import RULE_NAMES, TOOLS, cedar_policies, kebab, rules_matched
from tests.gateway.rule_cases import RULE_CASES

ARN = "arn:aws:bedrock-agentcore:us-east-1:1:gateway/gw-1"


@pytest.mark.parametrize("tool,facts,expected", RULE_CASES)
def test_rules_matched_table(tool, facts, expected):
    assert sorted(rules_matched(tool, facts)) == sorted(expected)


def test_every_rule_has_a_deny_case():
    hit = {r for _, _, exp in RULE_CASES for r in exp}
    assert hit == set(RULE_NAMES)


def test_missing_fact_is_its_own_rule():
    assert rules_matched("buy_listing", {"user_sub": "f", "price_cents": 1}) == ["missing_facts"]
    assert rules_matched("get_inventory", {}) == []


def test_policies_are_validator_safe():
    """The engine type-checks against optional schema attributes: every access must be guarded by `has ... &&`,
    and no policy may use the `!(has x) ||` form (it fails validation and then denies every call)."""
    for name, text in cedar_policies(ARN).items():
        assert "||" not in text.split("when", 1)[1] or name == "missing_facts", name
    mf = cedar_policies(ARN)["missing_facts"]
    assert "!(context.input has price_cents)" in mf and '"Market___buy_listing"' in mf


def test_policy_names():
    assert set(cedar_policies(ARN)) == {"collector_tools", *RULE_NAMES}
    assert len(RULE_NAMES) == 16 and "missing_facts" in RULE_NAMES


def test_forbid_text_uses_context_input():
    text = cedar_policies(ARN)["over_market_price"]
    assert text.startswith("forbid")
    assert "context.input has price_cents && context.input has market_cents && " \
           "(context.input.price_cents * 100 > context.input.market_cents * 120)" in text
    assert 'AgentCore::Action::"Market___buy_listing"' in text
    assert f'AgentCore::Gateway::"{ARN}"' in text


def test_permit_reads_user_role():
    text = cedar_policies(ARN)["collector_tools"]
    assert text.startswith("permit") and "context.input.user_role" in text
    for tool, target in TOOLS.items():
        assert f'"{target}___{tool}"' in text


def test_graded_final_sale_allows_listed_reasons():
    text = cedar_policies(ARN)["graded_final_sale"]
    for r in ("shipping_damage", "unexpected_damage", "wrong_item"):
        assert f'"{r}"' in text


def test_kebab():
    assert kebab("over_market_price") == "over-market-price"
