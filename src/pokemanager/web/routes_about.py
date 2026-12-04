"""Public About tab: what the project is, how it grew from the proposal, references, and how Claude was used."""
from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse

from pokemanager.models import User
from pokemanager.web.auth import optional_user

router = APIRouter()


@router.get("/about", response_class=HTMLResponse)
def about(request: Request, user: User | None = Depends(optional_user)):
    return request.app.state.templates.TemplateResponse(request, "about.html", {"user": user})
