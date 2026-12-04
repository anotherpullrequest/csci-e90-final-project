"""Sign-in two ways, both ending in a server-side session: the Cognito hosted UI (authorization code + PKCE, no
client secret) and the header dropdown (Cognito USER_PASSWORD_AUTH; the password goes straight to Cognito and is
never stored or logged)."""
import time
from urllib.parse import urlencode

from authlib.integrations.base_client.errors import OAuthError
from authlib.integrations.starlette_client import OAuth
from botocore.exceptions import ClientError
from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from starlette.concurrency import run_in_threadpool

from pokemanager.config import Settings
from pokemanager.gateway.jwt_verify import verify_id_token
from pokemanager.models import User
from pokemanager.web.security import same_origin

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
    return _start_session(request, token, claims)


def _start_session(request: Request, tokens: dict, claims: dict, next_path: str = "/") -> Response:
    """Create the session row and cookie. `tokens` uses authlib's keys (access_token, id_token, ...)."""
    data = {
        "sub": claims["sub"], "email": claims.get("email", ""),
        "role": "admin" if claims.get("role") == "admin" else "collector",
        "access_token": tokens.get("access_token"), "id_token": tokens.get("id_token"),
        "refresh_token": tokens.get("refresh_token"), "expires_at": tokens.get("expires_at"),
    }
    sid = _deps(request).repos.sessions.create(data, ttl_seconds=SESSION_TTL)
    if request.headers.get("hx-request"):
        resp = Response(status_code=200, headers={"HX-Redirect": next_path})
    else:
        resp = RedirectResponse(next_path, status_code=303)
    resp.set_cookie(COOKIE, sid, max_age=SESSION_TTL, httponly=True, secure=True, samesite="lax", path="/")
    return resp


def safe_next(value: str | None) -> str:
    """Only same-site paths: one leading slash, no scheme, no // or backslash tricks."""
    v = value or ""
    if not v.startswith("/") or v.startswith("//") or "\\" in v or any(ord(c) < 32 for c in v):
        return "/"
    return v


def _idp(request: Request):
    idp = getattr(request.app.state, "cognito_idp", None)
    if idp is None:
        import boto3
        idp = request.app.state.cognito_idp = boto3.client("cognito-idp", region_name=request.app.state.settings.region)
    return idp


BAD_CREDENTIALS = "Email or password is incorrect."
_ERRORS = {"NotAuthorizedException": BAD_CREDENTIALS, "UserNotFoundException": BAD_CREDENTIALS,
           "TooManyRequestsException": "Too many attempts. Wait a minute and try again.",
           "LimitExceededException": "Too many attempts. Wait a minute and try again."}


def _signin_error(request: Request, message: str, hosted: bool = False) -> HTMLResponse:
    return request.app.state.templates.TemplateResponse(request, "_signin_error.html",
                                                        {"message": message, "hosted": hosted})


@router.post("/auth/password", dependencies=[Depends(same_origin)])
async def password_signin(request: Request, email: str = Form(""), password: str = Form(""), next: str = Form("/")):
    if not email.strip() or not password:
        return _signin_error(request, BAD_CREDENTIALS)
    settings = request.app.state.settings
    try:
        res = await run_in_threadpool(_idp(request).initiate_auth, AuthFlow="USER_PASSWORD_AUTH",
                                      ClientId=settings.cognito_client_id,
                                      AuthParameters={"USERNAME": email.strip(), "PASSWORD": password})
    except ClientError as e:
        code = e.response.get("Error", {}).get("Code", "")
        return _signin_error(request, _ERRORS.get(code, "Sign-in isn't available right now."), hosted=code not in _ERRORS)
    result = res.get("AuthenticationResult")
    if not result:  # a challenge such as NEW_PASSWORD_REQUIRED: the hosted page handles those
        return _signin_error(request, "Finish sign-in on the Cognito page.", hosted=True)
    try:
        claims = verify_id_token(result["IdToken"], region=settings.region, user_pool_id=settings.cognito_user_pool_id,
                                 client_id=settings.cognito_client_id)
    except PermissionError:
        return _signin_error(request, "Sign-in isn't available right now.", hosted=True)
    tokens = {"access_token": result.get("AccessToken"), "id_token": result.get("IdToken"),
              "refresh_token": result.get("RefreshToken"), "expires_at": int(time.time()) + int(result.get("ExpiresIn", 3600))}
    return _start_session(request, tokens, claims, safe_next(next))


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
