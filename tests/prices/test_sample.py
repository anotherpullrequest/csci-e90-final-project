from datetime import date

from pokemanager.prices.sample import sample_walk


def test_walk_is_deterministic_and_ends_at_anchor():
    a = sample_walk("sv03.5-199", 28126, date(2026, 11, 29), 730)
    assert a == sample_walk("sv03.5-199", 28126, date(2026, 11, 29), 730)
    assert len(a) == 730 and a["2026-11-29"] == 28126 and min(a) == "2024-11-30"
    assert a != sample_walk("sv03.5-006", 28126, date(2026, 11, 29), 730)


def test_walk_never_below_one_cent():
    assert min(sample_walk("cheap", 1, date(2026, 11, 29), 730).values()) >= 1
