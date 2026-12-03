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
    assert f'href="/admin/activity/frank/s7#call-{sk}"' in page and "return-window" in page


def test_approvals_empty_state(boss):
    assert "Nothing waiting for review" in boss.get("/admin/approvals").text
