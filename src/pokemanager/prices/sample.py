"""Deterministic sample price history: a geometric random walk walked backwards from a real price."""
import math
import random
from datetime import date, timedelta

DAILY_VOLATILITY = 0.02
DAILY_DRIFT = 0.0008  # prices rise slightly over time, going forward


def sample_walk(card_id: str, anchor_cents: int, last_day: date, days: int) -> dict[str, int]:
    """`days` daily points ending on `last_day`, whose value there is exactly `anchor_cents`. Never below 1 cent."""
    rng = random.Random(card_id)
    cur, points = float(max(1, anchor_cents)), {}
    for back in range(days):
        day = last_day - timedelta(days=back)
        points[day.isoformat()] = anchor_cents if back == 0 else max(1, round(cur))
        cur = max(1.0, cur / math.exp(DAILY_DRIFT + DAILY_VOLATILITY * rng.gauss(0, 1)))
    return dict(sorted(points.items()))
