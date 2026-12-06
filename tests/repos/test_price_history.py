from pokemanager.models import CardHistory, CardPrices


def test_put_point_creates_then_adds_keys(repos):
    repos.price_history.put_point("c1", "2026-11-28", 1000, "holofoil")
    repos.price_history.put_point("c1", "2026-11-29", 1100, "holofoil")
    h = repos.price_history.get("c1")
    assert h.points == {"2026-11-28": 1000, "2026-11-29": 1100} and h.variant == "holofoil" and h.sample_until is None


def test_get_missing_is_none(repos):
    assert repos.price_history.get("nope") is None


def test_put_sample_never_overwrites_real_points(repos):
    repos.price_history.put_point("c1", "2026-11-29", 1100)
    repos.price_history.put_sample("c1", {"2026-11-27": 900, "2026-11-28": 950, "2026-11-29": 1}, "2026-11-28")
    h = repos.price_history.get("c1")
    assert h.points == {"2026-11-27": 900, "2026-11-28": 950, "2026-11-29": 1100} and h.sample_until == "2026-11-28"


def test_put_sample_rerun_replaces_old_sample_keeps_real(repos):
    repos.price_history.put_sample("c1", {"2026-11-27": 900}, "2026-11-27")
    repos.price_history.put_point("c1", "2026-11-28", 1000, "normal")
    repos.price_history.put_sample("c1", {"2026-11-27": 905}, "2026-11-27")
    h = repos.price_history.get("c1")
    assert h.points == {"2026-11-27": 905, "2026-11-28": 1000} and h.variant == "normal"


def test_get_many_batches_over_100(repos):
    for i in range(130):
        repos.price_history.put_point(f"c{i}", "2026-11-29", i + 1)
    got = repos.price_history.get_many([f"c{i}" for i in range(130)] + ["missing"])
    assert len(got) == 130 and got["c129"].points == {"2026-11-29": 130}


def test_set_raw_preserves_psa_and_creates_missing(repos):
    repos.prices.put(CardPrices("a", 100, {9: 30000}))
    repos.prices.set_raw("a", 27800)
    repos.prices.set_raw("b", 50)
    assert repos.prices.get("a") == CardPrices("a", 27800, {9: 30000})
    assert repos.prices.get("b") == CardPrices("b", 50, {})
    assert set(repos.prices.get_many(["a", "b", "zz"])) == {"a", "b"}


def test_get_many_keeps_sample_until_and_variant(repos):
    repos.price_history.put_point("c1", "2026-11-29", 1100, "holofoil")
    repos.price_history.put_sample("c1", {"2026-11-27": 900, "2026-11-28": 1000}, "2026-11-28")
    repos.price_history.put_point("c2", "2026-11-29", 5)
    got = repos.price_history.get_many(["c1", "c2"])
    assert got["c1"] == CardHistory("c1", {"2026-11-27": 900, "2026-11-28": 1000, "2026-11-29": 1100}, "2026-11-28", "holofoil")
    assert got["c2"] == CardHistory("c2", {"2026-11-29": 5}, None, None)
