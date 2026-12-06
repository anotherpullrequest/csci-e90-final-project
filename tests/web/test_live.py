import json
from html.parser import HTMLParser

from pokemanager.models import User
from pokemanager.web.auth import current_user, optional_user


def _attr(html: str, name: str) -> str:
    """The first value of attribute `name` as a browser would decode it."""
    found = []

    class P(HTMLParser):
        def handle_starttag(self, tag, attrs):
            for k, v in attrs:
                if k == name and not found:
                    found.append(v)
    P().feed(html)
    return found[0]


NODES = ("browser", "cloudfront", "alb", "web", "s3", "eventbridge", "stepfn", "identify", "grade", "ddb", "claude", "kb",
         "g-browser", "g-web", "runtime", "g-claude", "req", "cedar", "tool", "g-ddb", "resp", "decisions")


def test_live_page_for_collector(client):
    t = client.get("/live").text
    assert 'id="lane-photo"' in t and 'id="lane-gateway"' in t and 'id="upload-form"' in t and 'id="chat-form"' in t
    assert 'data-next="live"' in t and 'id="chat-toggle"' not in t
    for node in NODES:
        assert f'data-node="{node}"' in t, node


def test_live_page_explains_the_trace_under_the_form_box(client):
    t = client.get("/live").text
    assert 'id="how"' in t and "How the trace works" in t and "Estimated hops are marked" in t and "(est.)" in t
    assert t.index('id="pane-chat"') < t.index('id="how"') < t.index('class="right"')  # left column, below the tabs
    assert "History and replay" in t and "Confirm is yours, not the agent" in t


def test_live_redirects_admin(app, client):
    admin = User("adm", "adm@example.com", "admin")
    app.dependency_overrides[current_user] = lambda: admin
    app.dependency_overrides[optional_user] = lambda: admin
    r = client.get("/live", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/admin"


def test_history_fragment_empty_and_rows(client, deps):
    assert "Nothing yet" in client.get("/live/history").text
    deps.repos.decisions.record({"user_sub": "ash", "ts": 1, "tool": "buy_listing", "decision": "deny",
                                 "rule_id": "over_budget", "trusted_facts": {"listing_id": "L-1", "price_cents": 100}})
    deps.repos.decisions.record({"user_sub": "ash", "ts": 2, "tool": "admin_override", "decision": "approved",
                                 "source": "admin"})
    t = client.get("/live/history").text
    assert 'data-lane="gateway"' in t and 'data-outcome="DENY"' in t and "data-steps=" in t and "Admin review" in t
    assert t.count("data-steps=") == 1 and 'hx-trigger="every 5s [!document.hidden]"' in t
    steps = json.loads(_attr(t, "data-steps"))  # the attribute must survive HTML escaping intact
    assert any(st[1].get("cedar") == "deny" for st in steps)


def test_nav_has_live_for_collectors(client):
    assert 'href="/live"' in client.get("/architecture").text


def test_nav_has_no_live_when_signed_out(client_no_auth):
    assert 'href="/live"' not in client_no_auth.get("/architecture").text


def test_live_page_has_controller_hooks(client):
    t = client.get("/live").text
    for needle in ("pm:upload", "pm:tool", "pm:chat", "data-upload-status", "htmx:afterSwap", "window.pmLive",
                   "/confirmations/"):
        assert needle in t, needle


def test_confirm_outcome_is_read_from_the_confirmation_response_only(client):
    """A history or status poll swapping mid-confirm must not end the confirm trace (reviewer finding)."""
    t = client.get("/live").text
    js = t[t.index("pendingConfirm"):]
    assert "requestConfig" in js and 'indexOf("/confirmations/")' in js
    assert 'querySelectorAll("#chat-log .tool")' not in js  # outcome comes from the swapped element, not the last tool line


def test_history_and_trace_sit_side_by_side_under_the_diagram(client):
    """Like the mockup: one row under the diagram, history on the left, 'What it did' on the right."""
    html = client.get("/live").text
    row = html[html.index('class="below"'):]
    assert row.index('id="history"') < row.index('id="trace"')
    assert ".live .below { display:flex" in html
