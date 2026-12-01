import time

import pytest

from pokemanager.models import User
from pokemanager.web import routes_admin
from pokemanager.web.auth import current_user, optional_user


@pytest.fixture
def admin(app, client, deps):
    boss = User("adm", "admin@example.com", "admin")
    app.dependency_overrides[current_user] = lambda: boss
    app.dependency_overrides[optional_user] = lambda: boss
    app.dependency_overrides[routes_admin.user_emails] = lambda: {"frank": "frank@example.com"}
    now = int(time.time())
    rows = [
        {"user_sub": "frank", "session_id": "s1", "ts": now - 10, "call_id": "1", "tool": "buy_listing",
         "decision": "deny", "rule_id": "over_market_price", "rules_matched": ["over_market_price"],
         "trusted_facts": {"price_cents": 8000, "market_cents": 5000}, "agent_inputs": {"listing_id": "L-OVERPRICED"},
         "latency_ms": 12, "trace_id": None, "source": "agent"},
        {"user_sub": "frank", "session_id": "s1", "ts": now - 5, "call_id": "2", "tool": "buy_listing",
         "decision": "allow", "rule_id": None, "rules_matched": [],
         "trusted_facts": {"price_cents": 15000}, "agent_inputs": {"listing_id": "L-1", "price_cents": 1},
         "latency_ms": 9, "trace_id": "1-abc-def", "source": "confirm"},
        {"user_sub": "bob", "session_id": "s9", "ts": now - 90000, "call_id": "1", "tool": "get_orders",
         "decision": "allow", "rule_id": None, "rules_matched": [], "trusted_facts": {}, "agent_inputs": {},
         "latency_ms": 5, "trace_id": None, "source": "agent"},
    ]
    for r in rows:
        deps.repos.decisions.record(r)
    return client


def test_admin_requires_admin(client):
    assert client.get("/admin/activity").status_code == 403


def test_users_totals(admin):
    page = admin.get("/admin/activity").text
    assert "frank@example.com" in page and 'href="/admin/activity/frank"' in page
    assert 'data-allow="1"' in page and 'data-deny="1"' in page
    assert "bob" in page  # no email known → sub shown


def test_filters(admin):
    page = admin.get("/admin/activity?decision=deny").text
    assert "frank@example.com" in page and 'href="/admin/activity/bob"' not in page
    assert 'href="/admin/activity/bob"' not in admin.get("/admin/activity?since=24h").text
    assert 'href="/admin/activity/frank"' in admin.get("/admin/activity?rule=over_market_price").text


def test_sessions_page(admin):
    page = admin.get("/admin/activity/frank").text
    assert 'href="/admin/activity/frank/s1"' in page


def test_session_detail_highlights_forged_input(admin):
    page = admin.get("/admin/activity/frank/s1").text
    assert "over-market-price" in page and "L-OVERPRICED" in page
    assert 'class="diff"' in page  # agent said price_cents 1, trusted 15000
    assert "confirm" in page


def test_trace_link_omitted_without_trace_id(admin):
    page = admin.get("/admin/activity/frank/s1").text
    assert page.count("Open trace") == 1 and "1-abc-def" in page


def test_partial_refresh(admin):
    r = admin.get("/admin/activity/frank/s1", headers={"HX-Request": "true"})
    assert "<html" not in r.text and "over-market-price" in r.text
