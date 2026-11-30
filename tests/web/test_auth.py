from fastapi.testclient import TestClient


def test_unauthenticated_redirects_to_login(client_no_auth):
    for path in ("/add", "/cards/x", "/api/portfolio"):
        r = client_no_auth.get(path, follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"] == "/login", path


def test_home_is_public_landing_with_sign_in(client_no_auth):
    r = client_no_auth.get("/", follow_redirects=False)
    assert r.status_code == 200
    assert 'href="/login"' in r.text and "Sign in" in r.text
    assert "My collection" not in r.text and "Sign out" not in r.text


def test_healthz_needs_no_auth(client_no_auth):
    assert client_no_auth.get("/healthz").status_code == 200


def test_session_cookie_authenticates(app, deps):
    sid = deps.repos.sessions.create({"sub": "ash", "email": "ash@example.com", "role": "collector"})
    c = TestClient(app, base_url="https://testserver", cookies={"pm_sid": sid})
    r = c.get("/", follow_redirects=False)
    assert r.status_code == 200 and "ash@example.com" in r.text


def test_callback_creates_session_and_cookie(app, deps):
    async def fake_token(request):
        return {"access_token": "at", "id_token": "it", "refresh_token": "rt", "expires_at": 2_000_000_000,
                "userinfo": {"sub": "ash", "email": "ash@example.com", "role": "admin"}}

    app.state.oauth.cognito.authorize_access_token = fake_token
    c = TestClient(app, base_url="https://testserver")
    r = c.get("/auth/callback?code=x&state=y", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/"
    cookie = r.headers["set-cookie"]
    assert "pm_sid=" in cookie and "HttpOnly" in cookie and "Secure" in cookie and "samesite=lax" in cookie.lower()
    sid = r.cookies["pm_sid"]
    data = deps.repos.sessions.get(sid)
    assert data["sub"] == "ash" and data["role"] == "admin" and data["access_token"] == "at"


def test_logout_deletes_session(app, deps):
    sid = deps.repos.sessions.create({"sub": "ash", "email": "ash@example.com", "role": "collector"})
    c = TestClient(app, base_url="https://testserver", cookies={"pm_sid": sid})
    r = c.get("/logout", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("https://auth.example.com/logout?client_id=client")
    assert deps.repos.sessions.get(sid) is None


def test_callback_error_shows_retry_not_500(app):
    from authlib.integrations.base_client.errors import OAuthError

    async def boom(request):
        raise OAuthError(error="access_denied")

    app.state.oauth.cognito.authorize_access_token = boom
    r = TestClient(app, base_url="https://testserver").get("/auth/callback?error=access_denied", follow_redirects=False)
    assert r.status_code == 400 and "/login" in r.text
