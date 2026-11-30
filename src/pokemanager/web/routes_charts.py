"""JSON for the value charts: the user's whole collection, or one of their items."""
from datetime import UTC, date, datetime

from fastapi import APIRouter, Depends, HTTPException, Request

from pokemanager.models import User
from pokemanager.portfolio import card_series, portfolio_contributions, portfolio_series, range_start, summarize
from pokemanager.web.auth import current_user

router = APIRouter()
DEFAULT_RANGE = "1M"


def today() -> date:
    return datetime.now(UTC).date()


def _payload(key: str, series, sample_until: str | None, contributions=None, **extra) -> dict:
    return {"range": key, "points": [{"date": d.isoformat(), "cents": c} for d, c in series],
            "sample_until": sample_until, **summarize(series, contributions), **extra}


def _start(key: str, end: date, earliest: str | None) -> date:
    try:
        return range_start(key, end, date.fromisoformat(earliest) if earliest else None)
    except ValueError:
        raise HTTPException(400, "unknown range") from None


@router.get("/api/portfolio")
def portfolio(request: Request, range: str = DEFAULT_RANGE, user: User = Depends(current_user)):
    repos = request.app.state.deps.repos
    end = today()
    items = repos.inventory.list(user.sub)
    start = _start(range, end, min((i.added_at[:10] for i in items), default=None))
    if not items:
        return _payload(range, [], None)
    histories = repos.price_history.get_many({i.card_id for i in items})
    sample_until = max((h.sample_until for h in histories.values() if h.sample_until), default=None)
    return _payload(range, portfolio_series(items, histories, start, end), sample_until,
                    portfolio_contributions(items, histories, start, end))


@router.get("/api/items/{item_id}/history")
def item_history(item_id: str, request: Request, range: str = DEFAULT_RANGE, user: User = Depends(current_user)):
    repos = request.app.state.deps.repos
    item = repos.inventory.get(user.sub, item_id)
    if item is None:
        raise HTTPException(404, "not found")
    history = repos.price_history.get(item.card_id)
    end = today()
    start = _start(range, end, min(history.points, default=None) if history else None)
    return _payload(range, card_series(history, start, end), history.sample_until if history else None,
                    variant=history.variant if history else None)
