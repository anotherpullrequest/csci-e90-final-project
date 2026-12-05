"""Live tab: use the app on the left, watch the matching architecture lane light up on the right, and replay
any past transaction from the history underneath."""
from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from pokemanager.models import User
from pokemanager.web.auth import current_user
from pokemanager.web.live_history import history_rows

router = APIRouter()


def _render(request: Request, name: str, ctx: dict) -> HTMLResponse:
    return request.app.state.templates.TemplateResponse(request, name, ctx)


@router.get("/live", response_class=HTMLResponse)
def live(request: Request, user: User = Depends(current_user)):
    if user.role == "admin":  # admins have no Add card page and no assistant chat
        return RedirectResponse("/admin", status_code=303)
    rows = history_rows(request.app.state.deps.repos, user.sub)
    return _render(request, "live.html", {"user": user, "next": "live", "hide_chat": True, "rows": rows})


@router.get("/live/history", response_class=HTMLResponse)
def history(request: Request, user: User = Depends(current_user)):
    rows = history_rows(request.app.state.deps.repos, user.sub)
    return _render(request, "_live_history.html", {"user": user, "rows": rows})
