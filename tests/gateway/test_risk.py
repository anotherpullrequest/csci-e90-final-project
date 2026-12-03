from pokemanager.gateway.risk import mismatches, risk, verdict


def row(**kw):
    return {"tool": "buy_listing", "decision": "allow", "rules_matched": [], "trusted_facts": {}, "raw_inputs": {}, **kw}


def test_clean_allow_is_low():
    assert risk(row()) == ("low", [])


def test_policy_deny_is_high():
    level, why = risk(row(decision="deny", rules_matched=["over_market_price"], rule_id="over_market_price"))
    assert level == "high" and any("over-market-price" in w for w in why)


def test_confirm_deny_is_medium():
    r = row(decision="deny", rules_matched=["confirm_large_purchase"])
    assert risk(r)[0] == "medium" and verdict(r) == "confirm"


def test_mismatch_is_high():
    r = row(raw_inputs={"price_cents": 1}, trusted_facts={"price_cents": 15000})
    level, why = risk(r)
    assert level == "high" and "agent price_cents differs from trusted" in why
    assert mismatches(r) == ["price_cents"]


def test_error_is_high():
    assert risk(row(decision="error"))[0] == "high"


def test_multi_rule_is_medium():
    assert risk(row(rules_matched=["a", "b"]))[0] == "medium"


def test_big_allowed_amount_is_medium():
    assert risk(row(trusted_facts={"price_cents": 10001}))[0] == "medium"
    assert risk(row(trusted_facts={"price_cents": 10000}))[0] == "low"


def test_override_row_is_high():
    r = {"tool": "admin_override", "decision": "approved"}
    assert risk(r)[0] == "high" and verdict(r) == "approved"


def test_old_row_without_raw_inputs():
    assert risk({"tool": "get_orders", "decision": "allow"}) == ("low", [])


def test_type_normalisation_is_not_a_mismatch():
    r = row(raw_inputs={"ask_cents": "1500"}, trusted_facts={"ask_cents": 1500})
    assert mismatches(r) == [] and risk(r)[0] == "low"
