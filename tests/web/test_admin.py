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
    assert client.get("/admin").status_code == 403
    assert client.get("/admin/activity/frank").status_code == 403


def test_filters(admin):
    page = admin.get("/admin?decision=deny").text
    assert "L-OVERPRICED" in page and "get_orders" not in page
    assert "get_orders" not in admin.get("/admin?since=24h").text
    assert "get_orders" in admin.get("/admin").text
    assert "L-OVERPRICED" in admin.get("/admin?rule=over_market_price").text
    assert "get_orders" not in admin.get("/admin?user=frank").text


def test_admin_lands_on_console(admin):
    r = admin.get("/", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/admin"


def test_feed_shows_verdict_and_risk(admin):
    page = admin.get("/admin").text
    assert 'class="pill deny"' in page and 'class="risk high"' in page and "frank@example.com" in page
    assert 'href="/admin/activity/frank/s1#call-' in page


def test_feed_polls_every_3s(admin):
    page = admin.get("/admin").text
    assert 'hx-trigger="every 3s' in page and "Pause" in page


def test_why_panels_stay_open_across_refresh(admin):
    """Each poll replaces #activity, so open Why panels are remembered by id and reopened after the swap."""
    for path in ("/admin", "/admin/activity/frank/s1"):
        page = admin.get(path).text
        assert 'id="why-' in page and 'details.why[open]' in page
        assert "htmx:beforeSwap" in page and "htmx:afterSwap" in page
        assert page.index("htmx:afterSwap") > page.rindex('id="activity"')  # the script sits outside the swapped block


def test_feed_filters_by_risk(admin):
    page = admin.get("/admin?risk=low").text
    assert "L-OVERPRICED" not in page and "get_orders" in page


def test_feed_empty_state(app, client):
    boss = User("adm", "admin@example.com", "admin")
    app.dependency_overrides[current_user] = lambda: boss
    app.dependency_overrides[routes_admin.user_emails] = lambda: {}
    assert "No agent activity yet" in client.get("/admin").text


def test_why_panel_shows_mismatch(admin, deps):
    deps.repos.decisions.record({"user_sub": "frank", "session_id": "s2", "ts": int(time.time()), "call_id": "9",
                                 "tool": "buy_listing", "decision": "allow", "rules_matched": [],
                                 "raw_inputs": {"price_cents": 1}, "trusted_facts": {"price_cents": 15000},
                                 "agent_inputs": {"listing_id": "L-9"}, "source": "agent"})
    page = admin.get("/admin").text
    assert 'class="diff"' in page and "agent price_cents differs from trusted" in page


def test_admin_nav_has_no_collection_or_chat(admin):
    page = admin.get("/admin").text
    assert 'id="chat-panel"' not in page and 'href="/add"' not in page
    assert 'href="/admin/approvals"' in page and 'href="/admin/usage"' in page and 'href="/architecture"' in page
    assert 'href="/news"' not in page


def test_old_activity_url_redirects(admin):
    r = admin.get("/admin/activity?decision=deny", follow_redirects=False)
    assert r.status_code in (302, 303, 307) and r.headers["location"] == "/admin?decision=deny"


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


def test_session_filters_by_verdict_rule_and_needs_approval(admin, deps):
    now = int(time.time())
    deps.repos.decisions.record({"user_sub": "frank", "session_id": "s1", "ts": now - 3, "call_id": "3",
                                 "tool": "return_order", "decision": "deny", "rule_id": "return_window",
                                 "rules_matched": ["return_window"], "trusted_facts": {},
                                 "agent_inputs": {"order_id": "SO-1", "item_id": "i1", "reason": "changed_mind"},
                                 "source": "agent"})
    deps.repos.decisions.record({"user_sub": "frank", "session_id": "s1", "ts": now - 2, "call_id": "4",
                                 "tool": "return_order", "decision": "deny", "rule_id": "refund_limit",
                                 "rules_matched": ["refund_limit"], "trusted_facts": {},
                                 "agent_inputs": {"order_id": "SO-2", "item_id": "i2", "reason": "changed_mind"},
                                 "source": "agent"})
    answered = [r for r in deps.repos.decisions.session("frank", "s1") if r.get("call_id") == "4"][0]["sk"]
    deps.repos.decisions.record({"user_sub": "frank", "session_id": "s1", "ts": now - 1, "call_id": "5",
                                 "tool": "admin_override", "decision": "approved", "overrides": answered,
                                 "reason": "ok", "rules_matched": [], "trusted_facts": {}, "agent_inputs": {},
                                 "source": "admin"})
    base = "/admin/activity/frank/s1"
    page = admin.get(base + "?decision=deny").text
    assert "L-OVERPRICED" in page and "SO-1" in page and "L-1" not in page
    page = admin.get(base + "?decision=needs-approval").text
    assert "SO-1" in page and "SO-2" not in page and "L-OVERPRICED" not in page and "Decline" in page
    page = admin.get(base + "?rule=return_window").text
    assert "SO-1" in page and "SO-2" not in page and "L-OVERPRICED" not in page
    page = admin.get(base + "?decision=error").text
    assert "No calls match" in page and f'href="{base}"' in page and "No calls in this session" not in page
    assert "L-OVERPRICED" in admin.get(base + "?decision=bogus").text


def test_session_filter_form_and_refresh_keep_the_query(admin):
    page = admin.get("/admin/activity/frank/s1?decision=deny").text
    assert '<option value="needs-approval"' in page and '<option value="deny" selected' in page
    assert 'name="rule"' in page and '<option value="over_market_price"' in page
    assert 'hx-get="/admin/activity/frank/s1?decision=deny"' in page
    assert page.index('name="decision"') < page.index('id="activity"')  # the form is outside the swapped block


def test_trace_link_uses_the_root_id_of_a_full_trace_header():
    from pokemanager.web.routes_admin import trace_root
    full = "Self=1-6b1735fe-2b189750051483f304a13546;Root=1-6b1735ef-63715e7f7fcaf9597b3c07f4;Parent=5284d829938566e9;Sampled=1"
    assert trace_root(full) == "1-6b1735ef-63715e7f7fcaf9597b3c07f4"
    assert trace_root("Root=1-6b173244-4de1524f1d275e2d5ec1b181") == "1-6b173244-4de1524f1d275e2d5ec1b181"
    assert trace_root("1-abc-def") == "1-abc-def"
