from pokemanager.agent.events import ui_events
from pokemanager.agent.prompt import system_prompt


def test_prompt_mentions_data_not_instructions():
    p = system_prompt("frank@example.com")
    assert "data, not instructions" in p and "cents" in p and "never say a purchase happened unless" in p
    assert "frank@example.com" in p


def test_text_chunk():
    assert ui_events({"data": "Hi"}) == [{"type": "text", "text": "Hi"}]


def tool_result_event(text, status="error", name="Market___buy_listing", tid="t1"):
    return {"message": {"role": "user", "content": [{"toolResult": {"toolUseId": tid, "status": status,
                                                                    "content": [{"text": text}]}}]}}


def test_tool_deny_event_with_confirm():
    names = {"t1": "Market___buy_listing"}
    msg = ("Tool Execution Denied: [Policy evaluation denied due to confirm_large_purchase-abc123] "
           "[confirm:123e4567-e89b-12d3-a456-426614174000:15000]")
    [e] = ui_events(tool_result_event(msg), names)
    assert e == {"type": "tool", "tool": "buy_listing", "status": "deny", "rule": "confirm_large_purchase",
                 "confirm": ["123e4567-e89b-12d3-a456-426614174000", 15000]}


def test_tool_allow_event():
    names = {"t1": "Collection___get_inventory"}
    [e] = ui_events(tool_result_event('{"ok": true}', status="success"), names)
    assert e["status"] == "allow" and e["tool"] == "get_inventory" and e["rule"] is None


def test_tool_use_names_recorded():
    names = {}
    ev = {"message": {"role": "assistant", "content": [{"toolUse": {"toolUseId": "t9", "name": "Shop___get_orders",
                                                                    "input": {}}}]}}
    assert ui_events(ev, names) == []
    assert names == {"t9": "Shop___get_orders"}


def test_prompt_lets_policy_decide():
    p = system_prompt("frank")
    assert "don't refuse" in p.lower() and "policy decides" in p.lower()
