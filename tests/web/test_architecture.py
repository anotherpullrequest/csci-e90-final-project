def test_architecture_public(client_no_auth):
    r = client_no_auth.get("/architecture")
    assert r.status_code == 200 and 'src="/static/architecture.svg"' in r.text
    for name in ("AgentCore Gateway", "Cedar", "Bedrock", "DynamoDB", "Cognito"):
        assert name in r.text


def test_svg_served(client_no_auth):
    r = client_no_auth.get("/static/architecture.svg")
    assert r.status_code == 200 and "svg" in r.headers["content-type"]


def test_nav_has_architecture_link(client_no_auth, client):
    assert 'href="/architecture"' in client_no_auth.get("/").text
    assert 'href="/architecture"' in client.get("/news").text
