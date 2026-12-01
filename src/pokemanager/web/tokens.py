"""The signed-in user's Cognito access token, refreshed shortly before it expires."""
import time

import httpx
from fastapi import HTTPException, Request

from pokemanager.web.auth import COOKIE

REFRESH_MARGIN = 300  # longer than a Runtime turn (120 s), which reuses one token for every tool call


async def refresh_if_needed(data: dict, settings, http: httpx.AsyncClient, now: int) -> dict | None:
    """Return updated session data if the access token was refreshed, else None."""
    if int(data.get("expires_at") or 0) - REFRESH_MARGIN > now or not data.get("refresh_token"):
        return None
    r = await http.post(f"https://{settings.cognito_domain}/oauth2/token", timeout=10, data={
        "grant_type": "refresh_token", "client_id": settings.cognito_client_id,
        "refresh_token": data["refresh_token"]})
    r.raise_for_status()
    tok = r.json()
    return {**data, "access_token": tok["access_token"], "id_token": tok.get("id_token", data.get("id_token")),
            "expires_at": now + int(tok.get("expires_in", 3600))}


def _to_login(request: Request) -> HTTPException:
    if request.headers.get("HX-Request") == "true":  # htmx would swap the login page into the button
        return HTTPException(status_code=200, headers={"HX-Redirect": "/login"})
    return HTTPException(status_code=303, headers={"Location": "/login"})


async def access_token(request: Request) -> str:
    """FastAPI dependency: a valid access token for the session's user."""
    deps = request.app.state.deps
    sid = request.cookies.get(COOKIE, "")
    data = deps.repos.sessions.get(sid)
    if not data or not data.get("access_token"):
        raise _to_login(request)
    try:
        async with httpx.AsyncClient() as http:
            new = await refresh_if_needed(data, request.app.state.settings, http, int(time.time()))
    except httpx.HTTPError:
        raise _to_login(request) from None
    if new:
        deps.repos.sessions.update(sid, new)
        data = new
    return data["access_token"]
