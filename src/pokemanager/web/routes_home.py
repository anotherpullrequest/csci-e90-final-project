"""Front page content (news, drops, shops, card strip) and the opt-in nearby-shops lookup."""
import math
import time
from collections import defaultdict, deque
from datetime import UTC, datetime

import httpx
from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse

from pokemanager.frontpage.shops import ShopsError, shops_near
from pokemanager.models import User
from pokemanager.web.auth import optional_user

router = APIRouter()
TOP_TTL = 600
RATE, WINDOW = 30, 60
_TOP: dict = {}
_HITS: dict[str, deque] = defaultdict(deque)
_HTTP = httpx.Client()


def top_cards(repos, n: int = 12) -> list:
    """Highest-priced catalog cards that have an image, cached in process for 10 minutes."""
    hit = _TOP.get(n)
    if hit and hit[0] > time.time():
        return hit[1]
    cards = [c for c in repos.catalog.all_cards() if c.image_url]
    prices = repos.prices.get_many([c.card_id for c in cards]) if cards else {}
    ranked = sorted((c for c in cards if c.card_id in prices), key=lambda c: prices[c.card_id].raw_cents, reverse=True)
    _TOP[n] = (time.time() + TOP_TTL, ranked[:n])
    return ranked[:n]


def ago(iso: str, now: datetime | None = None) -> str:
    try:
        then = datetime.fromisoformat(iso)
    except (TypeError, ValueError):
        return ""
    secs = ((now or datetime.now(UTC)) - then).total_seconds()
    for unit, size in (("day", 86400), ("hour", 3600), ("minute", 60)):
        if secs >= size:
            k = int(secs // size)
            return f"{k} {unit}{'s' if k != 1 else ''} ago"
    return "just now"


def _safe(items: list[dict]) -> list[dict]:
    """Only http(s) links reach the page."""
    return [i for i in items if str(i.get("url") or i.get("osm_url") or "").startswith(("https://", "http://"))]


def home_context(request: Request, user: User | None) -> dict:
    repos = request.app.state.deps.repos
    rows = {k: repos.frontpage.get(k) for k in ("news", "drops", "shops#boston")}
    return {"user": user, "cards": top_cards(repos),
            "news": _safe((rows["news"] or {}).get("items", [])),
            "drops": _safe((rows["drops"] or {}).get("items", [])),
            "shops": _safe((rows["shops#boston"] or {}).get("items", [])),
            "news_updated": (rows["news"] or {}).get("fetched_at"), "place": "Boston"}


def render_home(request: Request, user: User | None):
    return request.app.state.templates.TemplateResponse(request, "landing.html", home_context(request, user))


@router.get("/news", response_class=HTMLResponse)
def news_page(request: Request, user: User | None = Depends(optional_user)):
    return render_home(request, user)


def _client_key(request: Request) -> str:
    fwd = request.headers.get("x-forwarded-for", "")
    return fwd.split(",")[-1].strip() if fwd else (request.client.host if request.client else "?")


def _limited(key: str, now: float) -> bool:
    q = _HITS[key]
    while q and q[0] <= now - WINDOW:
        q.popleft()
    if len(q) >= RATE:
        return True
    q.append(now)
    return False


def _coord(v: str | None, bound: float) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return round(f, 2) if math.isfinite(f) and -bound <= f <= bound else None


@router.get("/nearby", response_class=HTMLResponse)
def nearby(request: Request, lat: str | None = None, lon: str | None = None):
    """Shops near the visitor. Coordinates are rounded to ~1 km and never stored or logged.

    Errors are 200 fragments: htmx 1.9 does not swap 4xx responses, so a 400/429 would leave the note stuck."""
    t = request.app.state.templates
    la, lo = _coord(lat, 90), _coord(lon, 180)
    if la is None or lo is None:
        return t.TemplateResponse(request, "_shops.html", {"shops": [], "error": "That location didn't look right."})
    if _limited(_client_key(request), time.time()):
        return t.TemplateResponse(request, "_shops.html", {"shops": [], "error": "Too many lookups; try again soon."})
    try:
        shops = shops_near(la, lo, _HTTP, timeout=12)
    except ShopsError:
        return t.TemplateResponse(request, "_shops.html", {
            "shops": [], "error": "We couldn't reach the map service. Showing Boston instead — reload to try again."})
    return t.TemplateResponse(request, "_shops.html", {"shops": _safe(shops), "place": "you", "nearby": True})
