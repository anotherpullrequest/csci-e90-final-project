import time

import pytest

from pokemanager.web import routes_chat
from pokemanager.web.gateway_client import ToolOutcome, get_gateway
from pokemanager.web.tokens import access_token


class FakeGateway:
    def __init__(self, outcome=None):
        self.outcome = outcome or ToolOutcome("allow", None, {"ok": True, "price_cents": 15000}, "")
        self.calls = []

    async def call_tool(self, token, session_id, tool, args, source):
        self.calls.append((token, session_id, tool, args, source))
        return self.outcome


@pytest.fixture
def actions(app, client, deps):
    store = {"chat_session_id": "pm-" + "a" * 32}
    gw = FakeGateway()
    app.dependency_overrides[routes_chat.chat_store] = lambda: routes_chat.DictStore(store)
    app.dependency_overrides[access_token] = lambda: "tok"
    app.dependency_overrides[get_gateway] = lambda: gw
    client.gw, client.store, client.repos = gw, store, deps.repos
    return client


def pending(repos, sub="ash", created=None):
    return repos.pending_confirmations.create(sub, "buy_listing", {"listing_id": "L-FAIR150"}, 15000,
                                              created or int(time.time()))


def test_confirm_calls_gateway_once(actions):
    cid = pending(actions.repos)
    r = actions.post(f"/confirmations/{cid}")
    assert r.status_code == 200 and "Bought" in r.text and "$150.00" in r.text
    assert actions.gw.calls == [("tok", "pm-" + "a" * 32, "buy_listing", {"listing_id": "L-FAIR150"}, "confirm")]
    assert actions.repos.pending_confirmations.get(cid)["status"] == "confirmed"


def test_confirm_twice_second_refused(actions):
    cid = pending(actions.repos)
    actions.post(f"/confirmations/{cid}")
    r = actions.post(f"/confirmations/{cid}")
    assert "This confirmation expired; ask again." in r.text and len(actions.gw.calls) == 1


def test_confirm_expired(actions):
    cid = pending(actions.repos, created=int(time.time()) - 601)
    assert "expired" in actions.post(f"/confirmations/{cid}").text and actions.gw.calls == []


def test_confirm_other_user_refused(actions):
    cid = pending(actions.repos, sub="bob")
    assert "expired" in actions.post(f"/confirmations/{cid}").text and actions.gw.calls == []


def test_confirm_cross_origin_rejected(actions):
    cid = pending(actions.repos)
    r = actions.post(f"/confirmations/{cid}", headers={"Origin": "https://evil.example"})
    assert r.status_code == 403 and actions.gw.calls == []


def test_confirm_deny_shows_rule(actions):
    actions.gw.outcome = ToolOutcome("deny", "over_budget", None, "denied")
    cid = pending(actions.repos)
    assert "Not allowed: over-budget" in actions.post(f"/confirmations/{cid}").text


def test_confirm_sets_chat_note(actions):
    cid = pending(actions.repos)
    actions.post(f"/confirmations/{cid}")
    assert actions.store["chat_note"] == "User confirmed: buy_listing listing_id=L-FAIR150 for $150.00 → allow"


def test_expired_session_htmx_gets_hx_redirect(app, client_no_auth):
    from pokemanager.models import User
    from pokemanager.web.auth import current_user
    app.dependency_overrides[current_user] = lambda: User("ash", "a@x", "collector")
    r = client_no_auth.post("/items/x/grade", headers={"HX-Request": "true"}, follow_redirects=False)
    assert r.status_code == 200 and r.headers["HX-Redirect"] == "/login"
