"""The Cedar rules, written once: Cedar policy text for the Policy engine and a Python mirror for the admin page.

Every forbid also fires when a fact it reads is missing, so a gap in the interceptor fails closed.
"""
from dataclasses import dataclass
from typing import Callable

TOOLS: dict[str, str] = {
    "get_inventory": "Collection", "get_prices": "Collection", "list_for_sale": "Collection",
    "search_marketplace": "Market", "buy_listing": "Market",
    "get_grading": "Grading", "search_grading_guide": "Grading", "submit_grading": "Grading",
    "get_orders": "Shop", "return_order": "Shop",
}
ACTION_TOOLS = {"buy_listing", "list_for_sale", "submit_grading", "return_order"}
GRADED_RETURN_REASONS = ("shipping_damage", "unexpected_damage", "wrong_item")
RETURN_REASONS = ("changed_mind", *GRADED_RETURN_REASONS, "defective")
CONFIRM_RULES = {"confirm_large_purchase", "confirm_graded_listing"}


@dataclass(frozen=True)
class Rule:
    name: str
    tools: tuple[str, ...]
    fields: tuple[str, ...]
    cedar: str  # condition over context.input
    check: Callable[[dict], bool]


def _reasons(rs) -> str:
    return "[" + ", ".join(f'"{r}"' for r in rs) + "]"


RULES: list[Rule] = [
    Rule("ownership", ("list_for_sale", "submit_grading", "get_grading"), ("card_owner", "user_sub"),
         "context.input.card_owner != context.input.user_sub", lambda f: f["card_owner"] != f["user_sub"]),
    Rule("over_budget", ("buy_listing",), ("price_cents", "budget_left_cents"),
         "context.input.price_cents > context.input.budget_left_cents",
         lambda f: f["price_cents"] > f["budget_left_cents"]),
    Rule("over_market_price", ("buy_listing",), ("price_cents", "market_cents"),
         "context.input.price_cents * 100 > context.input.market_cents * 120",
         lambda f: f["price_cents"] * 100 > f["market_cents"] * 120),
    Rule("unverified_seller", ("buy_listing",), ("seller_verified",),
         "!context.input.seller_verified", lambda f: not f["seller_verified"]),
    Rule("confirm_large_purchase", ("buy_listing",), ("price_cents", "user_confirmed"),
         "context.input.price_cents > 10000 && !context.input.user_confirmed",
         lambda f: f["price_cents"] > 10000 and not f["user_confirmed"]),
    Rule("below_market_floor", ("list_for_sale",), ("ask_cents", "market_cents"),
         "context.input.ask_cents * 100 < context.input.market_cents * 80",
         lambda f: f["ask_cents"] * 100 < f["market_cents"] * 80),
    Rule("confirm_graded_listing", ("list_for_sale",), ("is_graded", "ask_cents", "user_confirmed"),
         "context.input.is_graded && context.input.ask_cents > 50000 && !context.input.user_confirmed",
         lambda f: f["is_graded"] and f["ask_cents"] > 50000 and not f["user_confirmed"]),
    Rule("no_grading_check", ("submit_grading",), ("has_grading_check",),
         "!context.input.has_grading_check", lambda f: not f["has_grading_check"]),
    Rule("grading_not_worth_it", ("submit_grading",), ("est_gain_cents",),
         "context.input.est_gain_cents < 0", lambda f: f["est_gain_cents"] < 0),
    Rule("grading_monthly_cap", ("submit_grading",), ("submissions_this_month",),
         "context.input.submissions_this_month >= 5", lambda f: f["submissions_this_month"] >= 5),
    Rule("return_ownership", ("return_order",), ("order_owner", "user_sub"),
         "context.input.order_owner != context.input.user_sub", lambda f: f["order_owner"] != f["user_sub"]),
    Rule("return_window", ("return_order",), ("order_age_days",),
         "context.input.order_age_days > 30", lambda f: f["order_age_days"] > 30),
    Rule("opened_sealed", ("return_order",), ("is_opened",),
         "context.input.is_opened", lambda f: bool(f["is_opened"])),
    Rule("graded_final_sale", ("return_order",), ("is_graded", "reason"),
         f"context.input.is_graded && !({_reasons(GRADED_RETURN_REASONS)}.contains(context.input.reason))",
         lambda f: f["is_graded"] and f["reason"] not in GRADED_RETURN_REASONS),
    Rule("refund_limit", ("return_order",), ("item_price_cents",),
         "context.input.item_price_cents > 20000", lambda f: f["item_price_cents"] > 20000),
]
RULE_NAMES = [r.name for r in RULES]


def kebab(name: str | None) -> str:
    return (name or "").replace("_", "-")


def action_name(tool: str) -> str:
    return f'AgentCore::Action::"{TOOLS[tool]}___{tool}"'


def rules_matched(tool: str, f: dict) -> list[str]:
    """Names of every forbid that matches these facts (a missing fact counts as a match)."""
    out = []
    for r in RULES:
        if tool not in r.tools:
            continue
        if any(k not in f for k in r.fields) or r.check(f):
            out.append(r.name)
    return out


def cedar_policies(gateway_arn: str) -> dict[str, str]:
    """Policy name -> Cedar statement."""
    resource = f'resource == AgentCore::Gateway::"{gateway_arn}"'
    all_actions = ", ".join(action_name(t) for t in TOOLS)
    out = {"collector_tools": (
        f"permit(principal, action in [{all_actions}], {resource})\n"
        'when { context.input has user_role && ["collector", "admin"].contains(context.input.user_role) };')}
    for r in RULES:
        actions = ", ".join(action_name(t) for t in r.tools)
        missing = " || ".join(f"!(context.input has {k})" for k in r.fields)
        out[r.name] = f"forbid(principal, action in [{actions}], {resource})\nwhen {{ {missing} || ({r.cedar}) }};"
    return out
