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
