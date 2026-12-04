import logging

import pytest
from botocore.exceptions import ClientError
from fastapi.testclient import TestClient

from pokemanager.web import auth

BASE = "https://testserver"


class FakeIdp:
    def __init__(self, result=None, error=None):
        self.result, self.error, self.calls = result, error, []

    def initiate_auth(self, **kw):
        self.calls.append(kw)
        if self.error:
            raise ClientError({"Error": {"Code": self.error, "Message": "x"}}, "InitiateAuth")
        return self.result


OK = {"AuthenticationResult": {"AccessToken": "at", "IdToken": "it", "RefreshToken": "rt", "ExpiresIn": 3600}}


@pytest.fixture
def signin(app, monkeypatch):
    monkeypatch.setattr(auth, "verify_id_token",
                        lambda tok, **kw: {"sub": "frank", "email": "frank@example.com", "role": "admin"})

    def go(idp, data=None, origin=BASE):
        app.state.cognito_idp = idp
        c = TestClient(app, base_url="https://testserver")
        form = {"email": "frank@example.com", "password": "pw-secret", "next": "/collection", **(data or {})}
        return c.post("/auth/password", data=form, headers={"Origin": origin, "HX-Request": "true"})
    return go


def test_password_signin_sets_session_and_hx_redirect(signin, deps):
    idp = FakeIdp(OK)
    r = signin(idp)
    assert r.status_code == 200 and r.headers["HX-Redirect"] == "/collection"
    assert idp.calls[0]["AuthFlow"] == "USER_PASSWORD_AUTH"
    assert idp.calls[0]["AuthParameters"] == {"USERNAME": "frank@example.com", "PASSWORD": "pw-secret"}
    cookie = r.headers["set-cookie"]
    assert "pm_sid=" in cookie and "HttpOnly" in cookie and "Secure" in cookie
    data = deps.repos.sessions.get(r.cookies["pm_sid"])
    assert data["role"] == "admin" and data["sub"] == "frank" and data["refresh_token"] == "rt"
    assert data["access_token"] == "at" and data["expires_at"] > 0


@pytest.mark.parametrize("code", ["NotAuthorizedException", "UserNotFoundException"])
def test_password_wrong_or_unknown_same_message(signin, code):
    r = signin(FakeIdp(error=code))
    assert r.status_code == 200 and "Email or password is incorrect" in r.text and "pm_sid" not in r.cookies


def test_password_challenge_points_to_hosted_page(signin):
    r = signin(FakeIdp({"ChallengeName": "NEW_PASSWORD_REQUIRED", "Session": "s"}))
    assert "Finish sign-in on the Cognito page" in r.text and 'href="/login"' in r.text


def test_password_throttled(signin):
    assert "Too many attempts" in signin(FakeIdp(error="TooManyRequestsException")).text


def test_password_requires_same_origin(signin):
    idp = FakeIdp(OK)
    assert signin(idp, origin="https://evil.example").status_code == 403 and not idp.calls


@pytest.mark.parametrize("nxt", ["//evil.com", "https://evil.com", "/\\evil.com", "", "collection"])
def test_password_next_rejects_offsite(signin, nxt):
    assert signin(FakeIdp(OK), {"next": nxt}).headers["HX-Redirect"] == "/"


def test_password_missing_fields(signin):
    idp = FakeIdp(OK)
    r = signin(idp, {"password": ""})
    assert "Email or password is incorrect" in r.text and not idp.calls


def test_password_not_logged(signin, caplog):
    caplog.set_level(logging.DEBUG)
    signin(FakeIdp(error="NotAuthorizedException"))
    signin(FakeIdp(OK))
    assert "pw-secret" not in caplog.text


def test_header_has_signin_dropdown(client_no_auth):
    html = client_no_auth.get("/").text
    assert "<details" in html and 'hx-post="/auth/password"' in html and 'href="/login"' in html
    assert 'type="password"' in html and 'autocomplete="current-password"' in html


def test_safe_next():
    assert auth.safe_next("/orders?x=1") == "/orders?x=1"
    assert auth.safe_next(None) == "/"
