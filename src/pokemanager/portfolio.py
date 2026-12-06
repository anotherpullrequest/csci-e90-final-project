"""Portfolio and single-card value series over daily price history. Money is integer cents, dates UTC."""
from bisect import bisect_right
from datetime import date, timedelta

from pokemanager.models import CardHistory, CatalogCard, InventoryItem

RANGES: dict[str, int | None] = {"1W": 7, "1M": 30, "3M": 90, "1Y": 365, "All": None}
SUMMARY_KEYS = ("start_cents", "end_cents", "change_cents", "change_pct", "day_change_cents", "day_change_pct",
                "added_cents", "total_change_cents", "total_change_pct", "day_total_change_cents",
                "day_total_change_pct")


def range_start(key: str, end: date, earliest: date | None) -> date:
    if key not in RANGES:
        raise ValueError(f"unknown range {key!r}")
    days = RANGES[key]
    return (earliest or end) if days is None else end - timedelta(days=days)


def _days(start: date, end: date) -> list[date]:
    return [start + timedelta(days=i) for i in range((end - start).days + 1)]


class _Prices:
    """Carry-forward lookup over one card's points."""

    def __init__(self, points: dict[str, int]):
        self.keys = sorted(points)
        self.points = points

    def on(self, day: date) -> int | None:
        i = bisect_right(self.keys, day.isoformat())
        return self.points[self.keys[i - 1]] if i else None


def price_on(points: dict[str, int], day: date) -> int | None:
    """The latest point on or before `day`; None before the first point."""
    return _Prices(points).on(day)


def card_series(history: CardHistory | None, start: date, end: date) -> list[tuple[date, int | None]]:
    prices = _Prices(history.points if history else {})
    return [(d, prices.on(d)) for d in _days(start, end)]


def portfolio_series(items: list[InventoryItem], histories: dict[str, CardHistory], start: date,
                     end: date) -> list[tuple[date, int]]:
    """Each day: the sum of owned items' prices, counting an item only from its added_at date."""
    owned = [(item.added_at[:10], _Prices(histories[item.card_id].points))
             for item in items if item.card_id in histories]
    series = []
    for d in _days(start, end):
        iso = d.isoformat()
        series.append((d, sum(p.on(d) or 0 for added, p in owned if added <= iso)))
    return series


def portfolio_contributions(items: list[InventoryItem], histories: dict[str, CardHistory], start: date,
                            end: date) -> dict[date, int]:
    """Value each card brought in on the day it was added, for cards added after `start` and up to `end`.

    Buying a card raises the collection's value but isn't a gain, so summarize() takes these out."""
    out: dict[date, int] = {}
    for item in items:
        added = date.fromisoformat(item.added_at[:10])
        if start < added <= end:
            history = histories.get(item.card_id)
            out[added] = out.get(added, 0) + ((_Prices(history.points).on(added) or 0) if history else 0)
    return out


def _pct(change: int, base: int | None) -> float | None:
    return round(change * 100 / base, 1) if base else None


def summarize(series: list[tuple[date, int | None]], contributions: dict[date, int] | None = None) -> dict:
    """Start and end are the first and last known values. `total_change_*` is the plain move of the line, which
    counts cards added along the way (`contributions`, summed as `added_cents`). `change_*` and `day_change_*`
    are market moves only: the value of cards added is subtracted, and percentages are over what was held plus
    added. The chart headline follows the total so it agrees with the line; the market move is shown apart."""
    known = [(d, v) for d, v in series if v is not None]
    if not known:
        return dict.fromkeys(SUMMARY_KEYS)
    contributions = contributions or {}
    (first_day, start), (last_day, end) = known[0], known[-1]
    added = sum(c for d, c in contributions.items() if first_day < d <= last_day)
    change = end - start - added
    day_change = day_pct = day_total = day_total_pct = None
    if len(known) > 1:
        prev_day, prev = known[-2]
        added_today = sum(c for d, c in contributions.items() if prev_day < d <= last_day)
        day_change = end - prev - added_today
        day_pct = _pct(day_change, prev + added_today)
        day_total, day_total_pct = end - prev, _pct(end - prev, prev)
    return {"start_cents": start, "end_cents": end, "change_cents": change, "change_pct": _pct(change, start + added),
            "day_change_cents": day_change, "day_change_pct": day_pct, "added_cents": added,
            "total_change_cents": end - start, "total_change_pct": _pct(end - start, start),
            "day_total_change_cents": day_total, "day_total_change_pct": day_total_pct}


def set_progress(items: list[InventoryItem], cards: list[CatalogCard]) -> list[dict]:
    """Per owned set: distinct catalog cards owned out of the catalog cards in that set."""
    by_id = {c.card_id: c for c in cards}
    owned: dict[str, set[str]] = {}
    for item in items:
        card = by_id.get(item.card_id)
        if card:
            owned.setdefault(card.set_id, set()).add(card.card_id)
    rows = []
    for set_id, ids in owned.items():
        in_set = [c for c in cards if c.set_id == set_id]
        total = len(in_set)
        rows.append({"set_id": set_id, "set_name": in_set[0].set_name, "owned": len(ids), "total": total,
                     "pct": len(ids) * 100 // total})
    return sorted(rows, key=lambda r: r["set_name"])
