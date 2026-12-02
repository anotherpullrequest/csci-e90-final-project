"""Request checks shared by form-posting routes."""
from fastapi import HTTPException, Request


def same_origin(request: Request) -> None:
    """Reject cross-site form posts (cookies are SameSite=Lax; this closes the rest)."""
    origin = request.headers.get("origin")
    if origin and origin.rstrip("/") != request.app.state.settings.base_url.rstrip("/"):
        raise HTTPException(403, "cross-origin request")
