import re

from pokemanager.web.routes_architecture import DIAGRAM


def test_architecture_public(client_no_auth):
    r = client_no_auth.get("/architecture")
    assert r.status_code == 200
    for name in ("AgentCore Gateway", "Cedar", "Bedrock", "DynamoDB", "Cognito"):
        assert name in r.text


def test_architecture_has_overview_sequence_and_rules(client_no_auth):
    html = client_no_auth.get("/architecture").text
    assert html.count('role="img"') == 2  # system overview + governed purchase sequence
    assert "System overview" in html and "A governed purchase, step by step" in html
    assert "Human in the loop" in html and "return-window" in html and "missing-facts" in html
    assert "Memory" not in html  # never built: chat history lives in the Runtime session


def test_nav_has_architecture_link(client_no_auth, client):
    assert 'href="/architecture"' in client_no_auth.get("/").text
    assert 'href="/architecture"' in client.get("/news").text


def test_every_clickable_element_opens_details(client_no_auth):
    html = client_no_auth.get("/architecture").text
    ids = re.findall(r'data-id="([\w-]+)"', html)  # the script's template literal is not an element
    assert len(ids) >= 40 and len(set(ids)) == len(ids)
    details = DIAGRAM["details"]
    assert set(ids) <= set(details), set(ids) - set(details)
    for key, d in details.items():
        assert d["zone"] in DIAGRAM["zones"], key
        assert set(d["next"]) <= set(details), (key, d["next"])
        assert all(r[0] in DIAGRAM["icons"] for r in d["r"]), key
    assert 'id="drawer"' in html and "const DIAGRAM =" in html and "Knowledge Base" in html
    assert 'data-id="step-13"' in html and 'data-id="kb"' in html and 'data-id="z-gw"' in html
