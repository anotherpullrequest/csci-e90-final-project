from datetime import date, timedelta

import pytest

from pokemanager.models import CardHistory, CatalogCard, InventoryItem
from pokemanager.portfolio import (RANGES, card_series, portfolio_series, price_on, range_start, set_progress,
                                   summarize)

D = date.fromisoformat


def H(card_id, points, sample_until=None):
    return CardHistory(card_id, points, sample_until)


def item(card_id, added, item_id=None):
    return InventoryItem("u", item_id or f"i-{card_id}-{added}", card_id, None, None, f"{added}T12:00:00Z")


def daily(start, n, cents):
    return {(D(start) + timedelta(days=i)).isoformat(): cents for i in range(n)}


def test_price_on_carries_forward_and_none_before_first():
    pts = {"2026-11-01": 100, "2026-11-05": 200}
    assert price_on(pts, D("2026-11-03")) == 100 and price_on(pts, D("2026-11-05")) == 200
    assert price_on(pts, D("2026-11-30")) == 200 and price_on(pts, D("2026-10-31")) is None


def test_card_series_one_entry_per_day():
    s = card_series(H("A", {"2026-11-02": 100}), D("2026-11-01"), D("2026-11-03"))
    assert s == [(D("2026-11-01"), None), (D("2026-11-02"), 100), (D("2026-11-03"), 100)]
    assert card_series(None, D("2026-11-01"), D("2026-11-02")) == [(D("2026-11-01"), None), (D("2026-11-02"), None)]


def test_portfolio_counts_item_only_from_added_date():
    hist = {"A": H("A", daily("2026-10-01", 60, 100)), "B": H("B", daily("2026-10-01", 60, 50))}
    s = portfolio_series([item("A", "2026-11-01"), item("B", "2026-11-03")], hist, D("2026-11-01"), D("2026-11-04"))
    assert [v for _, v in s] == [100, 100, 150, 150]


def test_days_before_first_item_are_zero():
    hist = {"A": H("A", daily("2026-10-01", 60, 100))}
    s = portfolio_series([item("A", "2026-11-03")], hist, D("2026-11-01"), D("2026-11-04"))
    assert [v for _, v in s] == [0, 0, 100, 100]


def test_portfolio_ignores_card_without_history():
    hist = {"A": H("A", daily("2026-10-01", 60, 100))}
    s = portfolio_series([item("A", "2026-11-01"), item("NOPE", "2026-11-01")], hist, D("2026-11-01"), D("2026-11-02"))
    assert [v for _, v in s] == [100, 100]


def test_duplicate_cards_count_twice():
    hist = {"A": H("A", daily("2026-10-01", 60, 100))}
    s = portfolio_series([item("A", "2026-11-01", "x"), item("A", "2026-11-01", "y")], hist, D("2026-11-01"),
                         D("2026-11-01"))
    assert s == [(D("2026-11-01"), 200)]


def test_summarize_change_and_day_change():
    days = [D("2026-11-01") + timedelta(days=i) for i in range(4)]
    s = summarize(list(zip(days, [0, 100, 120, 110])))
    assert s == {"start_cents": 0, "end_cents": 110, "change_cents": 110, "change_pct": None,
                 "day_change_cents": -10, "day_change_pct": -8.3, "added_cents": 0,
                 "total_change_cents": 110, "total_change_pct": None,
                 "day_total_change_cents": -10, "day_total_change_pct": -8.3}


def test_summarize_card_series_skips_none():
    days = [D("2026-11-01") + timedelta(days=i) for i in range(3)]
    s = summarize(list(zip(days, [None, 200, 250])))
    assert s["start_cents"] == 200 and s["change_cents"] == 50 and s["change_pct"] == 25.0
    assert s["day_change_cents"] == 50


def test_summarize_empty_and_all_none():
    from pokemanager.portfolio import SUMMARY_KEYS
    assert summarize([]) == dict.fromkeys(SUMMARY_KEYS)
    assert summarize([(D("2026-11-01"), None)]) == dict.fromkeys(SUMMARY_KEYS)


def test_range_lengths():
    end = D("2026-11-30")
    for k, n in {"1W": 7, "1M": 30, "3M": 90, "1Y": 365}.items():
        assert (end - range_start(k, end, None)).days == n
    assert set(RANGES) == {"1W", "1M", "3M", "1Y", "All"}
    assert range_start("All", end, D("2025-01-01")) == D("2025-01-01")
    assert range_start("All", end, None) == end
    with pytest.raises(ValueError):
        range_start("1m", end, None)


def test_set_progress_counts_distinct_cards():
    cards = [CatalogCard(f"s-{i}", f"c{i}", "s", "151", str(i), 165, None) for i in range(207)]
    cards.append(CatalogCard("o-1", "x", "o", "Other", "1", 10, None))
    items = [item("s-1", "2026-11-01", "a"), item("s-2", "2026-11-01", "b"), item("s-3", "2026-11-01", "c"),
             item("s-3", "2026-11-02", "d")]
    assert set_progress(items, cards) == [{"set_id": "s", "set_name": "151", "owned": 3, "total": 207, "pct": 1}]


def test_change_excludes_cards_added_during_range():
    from pokemanager.portfolio import portfolio_contributions
    hist = {"A": H("A", daily("2026-10-01", 60, 100)), "B": H("B", {"2026-11-03": 50, "2026-11-04": 60})}
    items = [item("A", "2026-11-01"), item("B", "2026-11-03")]
    start, end = D("2026-11-01"), D("2026-11-04")
    series = portfolio_series(items, hist, start, end)
    contrib = portfolio_contributions(items, hist, start, end)
    assert [v for _, v in series] == [100, 100, 150, 160] and contrib == {D("2026-11-03"): 50}
    s = summarize(series, contrib)
    assert s["start_cents"] == 100 and s["end_cents"] == 160
    assert s["change_cents"] == 10 and s["change_pct"] == 6.7
    assert s["day_change_cents"] == 10 and s["day_change_pct"] == 6.7
    # The line plots the total, so the headline follows it: cards added count, and the market move is shown apart.
    assert s["added_cents"] == 50 and s["total_change_cents"] == 60 and s["total_change_pct"] == 60.0
    assert s["day_total_change_cents"] == 10 and s["day_total_change_pct"] == 6.7


def test_total_change_counts_a_card_added_today():
    from pokemanager.portfolio import portfolio_contributions
    hist = {"A": H("A", daily("2026-10-01", 60, 100)), "B": H("B", daily("2026-10-01", 60, 900))}
    items = [item("A", "2026-11-01"), item("B", "2026-11-03")]
    start, end = D("2026-11-01"), D("2026-11-03")
    series = portfolio_series(items, hist, start, end)
    s = summarize(series, portfolio_contributions(items, hist, start, end))
    assert s["change_cents"] == 0 and s["day_change_cents"] == 0
    assert s["total_change_cents"] == 900 and s["total_change_pct"] == 900.0 and s["added_cents"] == 900
    assert s["day_total_change_cents"] == 900 and s["day_total_change_pct"] == 900.0


def test_all_range_growth_by_buying_is_not_a_gain():
    from pokemanager.portfolio import portfolio_contributions
    hist = {"A": H("A", daily("2026-10-01", 60, 20)), "B": H("B", daily("2026-10-01", 60, 980))}
    items = [item("A", "2026-11-01"), item("B", "2026-11-02")]
    series = portfolio_series(items, hist, D("2026-11-01"), D("2026-11-02"))
    s = summarize(series, portfolio_contributions(items, hist, D("2026-11-01"), D("2026-11-02")))
    assert s["change_cents"] == 0 and s["change_pct"] == 0.0 and s["day_change_cents"] == 0


def test_card_added_on_start_day_is_not_a_contribution():
    from pokemanager.portfolio import portfolio_contributions
    hist = {"A": H("A", daily("2026-10-01", 60, 100))}
    assert portfolio_contributions([item("A", "2026-11-01")], hist, D("2026-11-01"), D("2026-11-03")) == {}
