import pytest

from pokemanager.web import routes_chat
from pokemanager.web.tokens import access_token


class FakeRuntime:
    def __init__(self, events=None, fail=False):
        self.events, self.fail, self.calls = events or [], fail, []

    async def stream(self, token, session_id, message, name=None):
        self.calls.append((token, session_id, message))
        self.name = name
        if self.fail:
            raise RuntimeError("down")
        for e in self.events:
            yield e


@pytest.fixture
def chat(app, client):
    store = {}
    app.dependency_overrides[routes_chat.chat_store] = lambda: routes_chat.DictStore(store)
    app.dependency_overrides[access_token] = lambda: "tok"

    def use(runtime):
        app.dependency_overrides[routes_chat.get_runtime] = lambda: runtime
        return runtime
    client.use, client.store = use, store
    return client


def start(chat, text="What's my collection worth?"):
    r = chat.post("/chat", data={"message": text})
    assert r.status_code == 200
    import re
    return r, re.search(r'data-stream="/chat/stream/([\w-]+)"', r.text).group(1)


def test_chat_post_returns_stream_fragment(chat):
    chat.use(FakeRuntime())
    r, turn = start(chat)
    assert "What&#x27;s my collection worth?" in r.text and turn


def test_stream_relays_text_and_tool_events(chat):
    rt = chat.use(FakeRuntime([{"type": "text", "text": "You own "}, {"type": "text", "text": "$1.00"},
                               {"type": "tool", "tool": "buy_listing", "status": "deny", "rule": "over_market_price",
                                "confirm": None}, {"type": "done"}]))
    _, turn = start(chat)
    body = chat.get(f"/chat/stream/{turn}").text
    assert "You own " in body and "$1.00" in body and "Denied: over-market-price" in body
    assert "event: done" in body
    assert rt.calls[0][0] == "tok" and rt.calls[0][1].startswith("pm-") and len(rt.calls[0][1]) >= 33


def test_stream_renders_confirm_button(chat):
    chat.use(FakeRuntime([{"type": "tool", "tool": "buy_listing", "status": "deny", "rule": "confirm_large_purchase",
                           "confirm": ["123e4567-e89b-12d3-a456-426614174000", 15000]}]))
    _, turn = start(chat)
    body = chat.get(f"/chat/stream/{turn}").text
    assert 'hx-post="/confirmations/123e4567-e89b-12d3-a456-426614174000"' in body
    assert "Confirm $150.00 purchase" in body and "Needs your confirmation" in body


def test_read_tool_lines_link_to_their_pages(chat):
    chat.use(FakeRuntime([{"type": "tool", "tool": "search_marketplace", "status": "allow", "rule": None,
                           "confirm": None},
                          {"type": "tool", "tool": "get_orders", "status": "allow", "rule": None, "confirm": None},
                          {"type": "tool", "tool": "get_inventory", "status": "allow", "rule": None, "confirm": None},
                          {"type": "tool", "tool": "buy_listing", "status": "allow", "rule": None, "confirm": None}]))
    _, turn = start(chat)
    body = chat.get(f"/chat/stream/{turn}").text
    assert '<a href="/marketplace" target="_blank" rel="noopener">Searched the marketplace</a>' in body
    assert '<a href="/orders" target="_blank" rel="noopener">Read your Shop orders</a>' in body
    assert '<a href="/" target="_blank" rel="noopener">Checked your collection</a>' in body
    assert '<div class="tool ok">Buy</div>' in body


def test_chat_js_renders_markdown_and_links_ids(chat, seeded):
    js = chat.get("/").text
    assert "function renderMarkdown" in js and '"/marketplace?q=" + id + "#listing-" + id' in js
    assert '"/orders#order-" + id' in js and "text.innerHTML = renderMarkdown(raw)" in js
    assert "m.innerHTML = linkIds(escapeHtml(m.textContent))" in js


def test_stream_runtime_error_message(chat):
    chat.use(FakeRuntime(fail=True))
    _, turn = start(chat)
    assert "The assistant is unavailable right now" in chat.get(f"/chat/stream/{turn}").text


def test_stream_unknown_turn(chat):
    chat.use(FakeRuntime())
    assert chat.get("/chat/stream/nope").status_code == 404


def test_turn_is_single_use(chat):
    chat.use(FakeRuntime([{"type": "done"}]))
    _, turn = start(chat)
    chat.get(f"/chat/stream/{turn}")
    assert chat.get(f"/chat/stream/{turn}").status_code == 404


def test_chat_note_prepended(chat):
    rt = chat.use(FakeRuntime([{"type": "done"}]))
    chat.store["chat_note"] = "User confirmed: bought L-1 for $150.00"
    _, turn = start(chat, "thanks")
    chat.get(f"/chat/stream/{turn}")
    assert rt.calls[0][2].startswith("[User confirmed: bought L-1 for $150.00]") and rt.calls[0][2].endswith("thanks")
    assert "chat_note" not in chat.store


def test_new_chat_resets_session(chat):
    rt = chat.use(FakeRuntime([{"type": "done"}]))
    _, t1 = start(chat)
    chat.get(f"/chat/stream/{t1}")
    chat.post("/chat/new")
    _, t2 = start(chat)
    chat.get(f"/chat/stream/{t2}")
    assert rt.calls[0][1] != rt.calls[1][1]


def test_chat_requires_login(client_no_auth):
    r = client_no_auth.post("/chat", data={"message": "hi"}, follow_redirects=False)
    assert r.status_code == 303


def test_panel_on_signed_in_pages(chat, seeded):
    assert 'id="chat-panel"' in chat.get("/").text


def test_stream_sends_display_name(chat):
    rt = chat.use(FakeRuntime([{"type": "done"}]))
    _, turn = start(chat)
    chat.get(f"/chat/stream/{turn}")
    assert rt.name == "Ash"


def test_runtime_client_puts_name_in_payload():
    import asyncio
    import json

    import httpx

    from pokemanager.web.runtime_client import RuntimeClient
    seen = {}

    def handler(req):
        seen.update(json.loads(req.content))
        return httpx.Response(200, text='data: {"type": "done"}\n')

    async def run():
        rc = RuntimeClient("us-east-1", "arn:x", httpx.AsyncClient(transport=httpx.MockTransport(handler)))
        return [e async for e in rc.stream("t", "s", "hi", name="Ash")]
    asyncio.run(run())
    assert seen["user_name"] == "Ash"


def test_panel_has_close_button(chat, seeded):
    html = chat.get("/").text
    assert 'id="chat-close"' in html and 'aria-label="Close assistant"' in html
    assert "has-chat" in html


def test_stream_emits_tool_event_as_json(chat):
    chat.use(FakeRuntime([{"type": "tool", "tool": "buy_listing", "status": "deny", "rule": "over_budget",
                           "confirm": None}]))
    _, turn = start(chat)
    body = chat.get(f"/chat/stream/{turn}").text
    assert 'event: tool\ndata: {"tool": "buy_listing", "status": "deny", "rule": "over_budget", "confirm": null}' in body
    assert body.index("event: tool") < body.index("event: html")


def test_home_page_chat_panel_dispatches_live_events(client, seeded):
    t = client.get("/").text
    assert "pm:tool" in t and "pm:chat" in t and 'id="chat-toggle"' in t
