import time

import pytest

from pokemanager.models import User
from pokemanager.repos.market import month_of
from pokemanager.web import routes_admin
from pokemanager.web.auth import current_user, optional_user

BASE = "https://testserver"


def deny_row(deps, rules=("return_window",), inputs=None, ts=None, session="s7"):
    inputs = {"order_id": "SO-1", "item_id": "i1", "reason": "changed_mind"} if inputs is None else inputs
    deps.repos.decisions.record({"user_sub": "frank", "session_id": session, "ts": ts or int(time.time()),
                                 "call_id": "1", "tool": "return_order", "decision": "deny",
                                 "rule_id": rules[0], "rules_matched": list(rules), "agent_inputs": inputs,
                                 "trusted_facts": {}, "source": "agent"})
    rows = [r for r in deps.repos.decisions.session("frank", session) if r["tool"] == "return_order"]
    return rows[-1]["sk"]


@pytest.fixture
def boss(app, client, deps):
    admin = User("adm", "admin@example.com", "admin")
    app.dependency_overrides[current_user] = lambda: admin
    app.dependency_overrides[optional_user] = lambda: admin
    app.dependency_overrides[routes_admin.user_emails] = lambda: {"frank": "frank@example.com"}
    deps.repos.shop_orders.put({"user_sub": "frank", "order_id": "SO-1", "ordered_at": "2026-01-02", "items": [
        {"item_id": "i1", "name": "Pikachu", "price_cents": 3000, "returned": False}]})
    return client


def approve(c, sk, reason="Customer is a regular; goodwill", origin=BASE):
    return c.post("/admin/returns/approve", data={"user_sub": "frank", "sk": sk, "reason": reason},
                  headers={"Origin": origin})


def credit(deps):
    return deps.repos.wallets.get("frank", month_of(int(time.time())))["credit_cents"]


def test_timeline_shows_approve_buttons(boss, deps):
    deny_row(deps)
    page = boss.get("/admin/activity/frank/s7").text
    assert "Approve exception" in page and "Decline" in page


def test_approve_refunds_once_and_records_override(boss, deps):
    sk = deny_row(deps)
    r = approve(boss, sk)
    assert r.status_code == 200 and "Approved by admin" in r.text and "$30.00" in r.text
    assert credit(deps) == 3000
    rows = deps.repos.decisions.session("frank", "s7")
    [ov] = [x for x in rows if x["tool"] == "admin_override"]
    assert ov["decision"] == "approved" and ov["overrides"] == sk and ov["admin_sub"] == "adm"
    assert [x for x in rows if x["sk"] == sk][0]["decision"] == "deny"
    again = approve(boss, sk)
    assert "already" in again.text and credit(deps) == 3000


def test_ownership_deny_not_approvable(boss, deps):
    sk = deny_row(deps, rules=("return_ownership",))
    assert "Not approvable" in boss.get("/admin/activity/frank/s7").text
    assert approve(boss, sk).status_code == 400 and credit(deps) == 0


def test_decline_records_without_money(boss, deps):
    sk = deny_row(deps)
    r = boss.post("/admin/returns/decline", data={"user_sub": "frank", "sk": sk, "reason": "No"},
                  headers={"Origin": BASE})
    assert "Declined by admin" in r.text and credit(deps) == 0
    assert any(x.get("decision") == "declined" for x in deps.repos.decisions.session("frank", "s7"))


def test_collector_cannot_approve(client, deps):
    sk = deny_row(deps)
    r = client.post("/admin/returns/approve", data={"user_sub": "frank", "sk": sk, "reason": "x"},
                    headers={"Origin": BASE})
    assert r.status_code == 403 and credit(deps) == 0


def test_cross_origin_approve_rejected(boss, deps):
    sk = deny_row(deps)
    assert approve(boss, sk, origin="https://evil.example").status_code == 403 and credit(deps) == 0


def test_approve_requires_reason(boss, deps):
    sk = deny_row(deps)
    assert "reason" in approve(boss, sk, reason="  ").text.lower() and credit(deps) == 0


def test_approve_missing_inputs_is_graceful(boss, deps):
    sk = deny_row(deps, inputs={"reason": "changed_mind"})
    r = approve(boss, sk)
    assert r.status_code == 200 and "Can't approve" in r.text and credit(deps) == 0
    assert not [x for x in deps.repos.decisions.session("frank", "s7") if x["tool"] == "admin_override"]


def test_pending_excludes_returned_and_collapses_repeats(boss, deps):
    from pokemanager.web.routes_admin_actions import pending_returns
    now = int(time.time())
    deny_row(deps, ts=now - 20)
    deny_row(deps, ts=now - 10)
    assert len(pending_returns(deps.repos, deps.repos.decisions.all_rows())) == 1
    deps.repos.returns.add("frank", {"order_id": "SO-1", "item_id": "i1", "reason": "x", "refund_cents": 1,
                                     "created_at": now})
    assert pending_returns(deps.repos, deps.repos.decisions.all_rows()) == []


def test_approvals_page_lists_pending(boss, deps):
    sk = deny_row(deps)
    page = boss.get("/admin/approvals").text
    assert f'href="/admin/activity/frank/s7?decision=needs-approval#call-{sk}"' in page and "return-window" in page


def test_approvals_empty_state(boss):
    assert "Nothing waiting for review" in boss.get("/admin/approvals").text


def test_orders_lists_all_users(boss, deps):
    deps.repos.shop_orders.put({"user_sub": "bob", "order_id": "SO-B", "ordered_at": "2026-11-30", "items": [
        {"item_id": "i1", "name": "Eevee", "price_cents": 900, "returned": False}]})
    deps.repos.market_orders.add("bob", {"listing_id": "L1", "card_id": "c1", "price_cents": 1500, "created_at": 1})
    page = boss.get("/admin/orders").text
    assert "SO-1" in page and "SO-B" in page and "Marketplace" in page and "$15.00" in page
    page = boss.get("/admin/orders?user=frank").text
    assert "SO-1" in page and "SO-B" not in page


def test_usage_stats_counts():
    from pokemanager.web.routes_admin_actions import usage_stats
    now = 1_800_000_000
    rows = [{"user_sub": "a", "session_id": "s1", "ts": now - 100, "decision": "allow", "tool": "get_orders"},
            {"user_sub": "a", "session_id": "s1", "ts": now - 90, "decision": "deny", "tool": "buy_listing",
             "rule_id": "over_budget", "rules_matched": ["over_budget"]},
            {"user_sub": "b", "session_id": "s2", "ts": now - 8 * 86400, "decision": "deny", "tool": "buy_listing",
             "rule_id": "over_budget", "rules_matched": ["over_budget"]}]
    s = usage_stats(rows, orders=[{"x": 1}, {"x": 2}], returns=[{"refund_cents": 500}], now=now)
    assert s["active_users"] == 2 and s["sessions_24h"] == 1 and s["sessions_7d"] == 1 and s["sessions_all"] == 2
    assert len(s["daily"]) == 14 and s["daily"][-1] == {"day": "2027-01-15", "allow": 1, "deny": 1}
    assert s["deny_rate"] == 67 and s["top_rules"] == [("over_budget", 2)]
    assert s["per_tool"] == {"buy_listing": 2, "get_orders": 1}
    assert s["orders_count"] == 2 and s["returns_count"] == 1 and s["refunds_cents"] == 500


def test_usage_page_has_chart_and_user_table(boss, deps):
    deny_row(deps)
    page = boss.get("/admin/usage").text
    assert "<canvas" in page and 'href="/admin/activity/frank"' in page and 'data-deny="1"' in page


def test_usage_empty_state(boss):
    assert "No agent activity yet" in boss.get("/admin/usage").text


def test_audit_write_failure_is_logged(boss, deps, monkeypatch, capsys):
    sk = deny_row(deps)
    real = deps.repos.decisions.record

    def boom(row):
        if row.get("tool") == "admin_override":
            raise RuntimeError("ddb down")
        return real(row)
    monkeypatch.setattr(deps.repos.decisions, "record", boom)
    r = approve(boss, sk)
    assert r.status_code == 200 and "audit record failed" in r.text
    assert '"severity": "high"' in capsys.readouterr().out


def test_decision_form_keeps_input_on_error(boss, deps):
    deny_row(deps)
    page = boss.get("/admin/activity/frank/s7").text
    assert 'hx-target="next .decide-result"' in page and 'class="decide-result"' in page


def test_timeline_poll_pauses_while_deciding(boss, deps):
    deny_row(deps)
    page = boss.get("/admin/activity/frank/s7").text
    assert "every 5s [!document.activeElement.closest('.decide')]" in page
