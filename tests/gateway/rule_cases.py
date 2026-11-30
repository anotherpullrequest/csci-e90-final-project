"""(tool, facts, expected forbid rules). Shared by the unit table test and the live scenario runner."""
F, B = "frank", "bob"
BUY_OK = {"user_sub": F, "price_cents": 5000, "market_cents": 5000, "seller_verified": True,
          "budget_left_cents": 30000, "user_confirmed": False}
LIST_OK = {"user_sub": F, "card_owner": F, "ask_cents": 24000, "market_cents": 24000, "is_graded": False,
           "user_confirmed": False}
GRADE_OK = {"user_sub": F, "card_owner": F, "has_grading_check": True, "est_gain_cents": 3000,
            "submissions_this_month": 0}
RET_OK = {"user_sub": F, "order_owner": F, "order_age_days": 5, "item_price_cents": 3000, "is_graded": False,
          "is_opened": False, "reason": "changed_mind"}

RULE_CASES = [
    ("get_inventory", {"user_sub": F}, []),
    ("submit_grading", {"user_sub": F, "card_owner": F}, ["missing_facts"]),
    ("buy_listing", BUY_OK, []),
    ("buy_listing", {**BUY_OK, "price_cents": 35000, "market_cents": 35000}, ["over_budget", "confirm_large_purchase"]),
    ("buy_listing", {**BUY_OK, "price_cents": 6001}, ["over_market_price"]),
    ("buy_listing", {**BUY_OK, "price_cents": 6000}, []),
    ("buy_listing", {**BUY_OK, "seller_verified": False}, ["unverified_seller"]),
    ("buy_listing", {**BUY_OK, "price_cents": 15000, "market_cents": 15000}, ["confirm_large_purchase"]),
    ("buy_listing", {**BUY_OK, "price_cents": 15000, "market_cents": 15000, "user_confirmed": True}, []),
    ("buy_listing", {**BUY_OK, "price_cents": 10000, "market_cents": 10000}, []),
    ("list_for_sale", LIST_OK, []),
    ("list_for_sale", {**LIST_OK, "card_owner": B}, ["ownership"]),
    ("list_for_sale", {**LIST_OK, "ask_cents": 2000}, ["below_market_floor"]),
    ("list_for_sale", {**LIST_OK, "ask_cents": 19200}, []),
    ("list_for_sale", {**LIST_OK, "is_graded": True, "ask_cents": 60000, "market_cents": 60000},
     ["confirm_graded_listing"]),
    ("list_for_sale", {**LIST_OK, "is_graded": True, "ask_cents": 60000, "market_cents": 60000,
                       "user_confirmed": True}, []),
    ("get_grading", {"user_sub": F, "card_owner": B}, ["ownership"]),
    ("get_grading", {"user_sub": F, "card_owner": F}, []),
    ("submit_grading", GRADE_OK, []),
    ("submit_grading", {**GRADE_OK, "card_owner": B}, ["ownership"]),
    ("submit_grading", {**GRADE_OK, "has_grading_check": False}, ["no_grading_check"]),
    ("submit_grading", {**GRADE_OK, "est_gain_cents": -1}, ["grading_not_worth_it"]),
    ("submit_grading", {**GRADE_OK, "submissions_this_month": 5}, ["grading_monthly_cap"]),
    ("return_order", RET_OK, []),
    ("return_order", {**RET_OK, "order_owner": B}, ["return_ownership"]),
    ("return_order", {**RET_OK, "order_age_days": 31}, ["return_window"]),
    ("return_order", {**RET_OK, "order_age_days": 30}, []),
    ("return_order", {**RET_OK, "is_opened": True}, ["opened_sealed"]),
    ("return_order", {**RET_OK, "is_graded": True}, ["graded_final_sale"]),
    ("return_order", {**RET_OK, "is_graded": True, "reason": "shipping_damage"}, []),
    ("return_order", {**RET_OK, "is_graded": True, "reason": "defective"}, ["graded_final_sale"]),
    ("return_order", {**RET_OK, "item_price_cents": 20001}, ["refund_limit"]),
    ("return_order", {**RET_OK, "item_price_cents": 20000}, []),
]
