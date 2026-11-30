"""Cognito hosted UI sign-in (authorization code + PKCE, no client secret) and server-side sessions."""
from urllib.parse import urlencode

from authlib.integrations.base_client.errors import OAuthError
from authlib.integrations.starlette_client import OAuth
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from pokemanager.config import Settings
from pokemanager.models import User

COOKIE = "pm_sid"
SESSION_TTL = 8 * 3600
router = APIRouter()


def build_oauth(settings: Settings) -> OAuth:
    oauth = OAuth()
    oauth.register(
        name="cognito",
        client_id=settings.cognito_client_id,
        server_metadata_url=(f"https://cognito-idp.{settings.region}.amazonaws.com/"
                             f"{settings.cognito_user_pool_id}/.well-known/openid-configuration"),
        client_kwargs={"scope": "openid email profile", "code_challenge_method": "S256",
                       "token_endpoint_auth_method": "none"},
    )
    return oauth


def _deps(request: Request):
    return request.app.state.deps


@router.get("/login")
async def login(request: Request):
    settings = request.app.state.settings
    return await request.app.state.oauth.cognito.authorize_redirect(request, f"{settings.base_url}/auth/callback")


@router.get("/auth/callback")
async def callback(request: Request):
    try:
        token = await request.app.state.oauth.cognito.authorize_access_token(request)
    except OAuthError:
        return HTMLResponse('<p>Sign-in didn\'t complete. <a href="/login">Try again</a></p>', status_code=400)
    claims = token.get("userinfo") or {}
    if not claims.get("sub"):
        raise HTTPException(400, "sign-in failed")
    data = {
        "sub": claims["sub"], "email": claims.get("email", ""),
        "role": "admin" if claims.get("role") == "admin" else "collector",
        "access_token": token.get("access_token"), "id_token": token.get("id_token"),
        "refresh_token": token.get("refresh_token"), "expires_at": token.get("expires_at"),
    }
    sid = _deps(request).repos.sessions.create(data, ttl_seconds=SESSION_TTL)
    resp = RedirectResponse("/", status_code=303)
    resp.set_cookie(COOKIE, sid, max_age=SESSION_TTL, httponly=True, secure=True, samesite="lax", path="/")
    return resp


@router.get("/logout")
async def logout(request: Request):
    settings = request.app.state.settings
    _deps(request).repos.sessions.delete(request.cookies.get(COOKIE, ""))
    query = urlencode({"client_id": settings.cognito_client_id, "logout_uri": f"{settings.base_url}/"})
    resp = RedirectResponse(f"https://{settings.cognito_domain}/logout?{query}", status_code=303)
    resp.delete_cookie(COOKIE, path="/")
    return resp


def optional_user(request: Request) -> User | None:
    """The signed-in user, or None (for public pages)."""
    data = _deps(request).repos.sessions.get(request.cookies.get(COOKIE, ""))
    if not data:
        return None
    return User(data["sub"], data.get("email", ""), "admin" if data.get("role") == "admin" else "collector")


def current_user(request: Request) -> User:
    user = optional_user(request)
    if user is None:
        raise HTTPException(status_code=303, headers={"Location": "/login"})
    return user


def require_admin(user: User = Depends(current_user)) -> User:
    if user.role != "admin":
        raise HTTPException(403, "admins only")
    return user
