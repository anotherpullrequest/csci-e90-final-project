"""JSON for the value charts: the user's whole collection, or one of their items."""
from datetime import UTC, date, datetime

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from pokemanager.models import User
from pokemanager.portfolio import RANGES, card_series, portfolio_contributions, portfolio_series, range_start, summarize
from pokemanager.web.auth import current_user
from pokemanager.web.collection_view import scope_items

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
def portfolio(request: Request, range: str = DEFAULT_RANGE, user: User = Depends(current_user),
              filter_: str = Query("", alias="filter")):
    """The requested range, plus every range under `ranges` so the page can switch without another request.

    `filter=set:<id>|series:<id>` (the collection page's dropdown value) scopes the chart to those cards and
    names the scope in `scope`; without it, or with an unknown id, the whole collection and `scope: null`."""
    state = request.app.state
    end = today()
    items = state.deps.repos.inventory.list(user.sub)
    scope = None
    if filter_ and items:
        items, scope = scope_items(items, state.deps.repos.catalog.get_many({i.card_id for i in items}), filter_)
    earliest = min((i.added_at[:10] for i in items), default=None)
    _start(range, end, earliest)
    histories = state.history.get_many({i.card_id for i in items}) if items else {}
    if not histories:
        return _payload(range, [], None, scope=scope, ranges={k: _payload(k, [], None, scope=scope) for k in RANGES})
    sample_until = max((h.sample_until for h in histories.values() if h.sample_until), default=None)

    def one(key: str) -> dict:
        start = _start(key, end, earliest)
        return _payload(key, portfolio_series(items, histories, start, end), sample_until,
                        portfolio_contributions(items, histories, start, end), scope=scope)

    ranges = {key: one(key) for key in RANGES}
    return {**ranges[range], "ranges": ranges}


@router.get("/api/items/{item_id}/history")
def item_history(item_id: str, request: Request, range: str = DEFAULT_RANGE, user: User = Depends(current_user)):
    state = request.app.state
    item = state.deps.repos.inventory.get(user.sub, item_id)
    if item is None:
        raise HTTPException(404, "not found")
    history = state.history.get(item.card_id)
    end = today()
    earliest = min(history.points, default=None) if history else None
    _start(range, end, earliest)
    variant = history.variant if history else None

    def one(key: str) -> dict:
        return _payload(key, card_series(history, _start(key, end, earliest), end),
                        history.sample_until if history else None, variant=variant)

    ranges = {key: one(key) for key in RANGES}
    return {**ranges[range], "ranges": ranges}
