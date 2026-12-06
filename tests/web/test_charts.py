from datetime import date, timedelta

import pytest

from pokemanager.models import CatalogCard, InventoryItem

TODAY = date(2026, 11, 30)
KEYS = ("start_cents", "end_cents", "change_cents", "change_pct", "day_change_cents", "day_change_pct")


@pytest.fixture(autouse=True)
def fixed_today(monkeypatch):
    from pokemanager.web import routes_charts
    monkeypatch.setattr(routes_charts, "today", lambda: TODAY)


@pytest.fixture
def history(deps):
    """sv03.5-199: one point a day for 60 days ending today, value = 10000 + day index; sample through 11-28."""
    start = TODAY - timedelta(days=59)
    for i in range(60):
        deps.repos.price_history.put_point("sv03.5-199", (start + timedelta(days=i)).isoformat(), 10000 + i, "holofoil")
    pts = {(start + timedelta(days=i)).isoformat(): 10000 + i for i in range(58)}
    deps.repos.price_history.put_sample("sv03.5-199", pts, "2026-11-28")
    deps.repos.inventory.add(InventoryItem("ash", "i1", "sv03.5-199", None, None, "2026-11-01T12:00:00Z"))
    return start


def test_portfolio_shape_and_values(client, history):
    d = client.get("/api/portfolio?range=1W").json()
    assert d["range"] == "1W" and len(d["points"]) == 8
    assert d["points"][0]["date"] == "2026-11-23" and d["points"][-1] == {"date": "2026-11-30", "cents": 10059}
    assert d["sample_until"] == "2026-11-28" and all(k in d for k in KEYS)
    assert d["end_cents"] == 10059 and d["day_change_cents"] == 1


def test_portfolio_all_starts_at_first_added(client, history):
    d = client.get("/api/portfolio?range=All").json()
    assert d["points"][0]["date"] == "2026-11-01"


def test_range_defaults_and_rejects_unknown(client, history):
    d = client.get("/api/portfolio").json()
    assert d["range"] == "1M" and len(d["points"]) == 31
    assert client.get("/api/portfolio?range=1m").status_code == 400
    assert client.get("/api/portfolio?range=5Y").status_code == 400
    assert client.get("/api/items/i1/history?range=1d").status_code == 400


def test_portfolio_empty_collection(client):
    d = client.get("/api/portfolio").json()
    assert d["points"] == [] and d["end_cents"] is None and d["sample_until"] is None


def test_item_history_shape_and_variant(client, history):
    d = client.get("/api/items/i1/history?range=1W").json()
    assert len(d["points"]) == 8 and d["variant"] == "holofoil" and d["end_cents"] == 10059
    assert d["sample_until"] == "2026-11-28"


def test_item_history_other_user_404(client, deps, history):
    deps.repos.inventory.add(InventoryItem("misty", "m1", "sv03.5-199", None, None, "2026-11-01T12:00:00Z"))
    assert client.get("/api/items/m1/history").status_code == 404


def test_item_history_without_prices_is_empty_not_error(client, deps):
    deps.repos.inventory.add(InventoryItem("ash", "p1", "sv03.5-025", None, None, "2026-11-01T12:00:00Z"))
    r = client.get("/api/items/p1/history")
    assert r.status_code == 200
    d = r.json()
    assert all(p["cents"] is None for p in d["points"]) and d["end_cents"] is None and d["variant"] is None


def test_item_history_all_starts_at_first_point(client, history):
    d = client.get("/api/items/i1/history?range=All").json()
    assert d["points"][0]["date"] == history.isoformat()


def test_portfolio_change_excludes_mid_range_purchase(client, deps, history):
    for i in range(60):
        deps.repos.price_history.put_point("sv03.5-006", (history + timedelta(days=i)).isoformat(), 2500)
    deps.repos.inventory.add(InventoryItem("ash", "i2", "sv03.5-006", None, None, "2026-11-29T12:00:00Z"))
    d = client.get("/api/portfolio?range=1W").json()
    assert d["start_cents"] == 10052 and d["end_cents"] == 10059 + 2500
    assert d["change_cents"] == 7 and d["day_change_cents"] == 1
    assert d["total_change_cents"] == 2507 and d["added_cents"] == 2500 and d["day_total_change_cents"] == 1


def test_portfolio_returns_every_range_in_one_response(client, history):
    d = client.get("/api/portfolio?range=1W").json()
    assert set(d["ranges"]) == {"1W", "1M", "3M", "1Y", "All"}
    assert d["ranges"]["1W"]["points"] == d["points"] and d["ranges"]["1W"]["end_cents"] == d["end_cents"]
    assert len(d["ranges"]["1M"]["points"]) == 31 and d["ranges"]["All"]["points"][0]["date"] == "2026-11-01"
    assert "ranges" not in d["ranges"]["1M"]


def test_item_history_returns_every_range_in_one_response(client, history):
    d = client.get("/api/items/i1/history").json()
    assert d["range"] == "1M" and len(d["ranges"]["1W"]["points"]) == 8
    assert d["ranges"]["All"]["points"][0]["date"] == history.isoformat() and d["ranges"]["All"]["variant"] == "holofoil"


def test_portfolio_reads_history_from_the_cache(client, deps, history):
    """A new point written after the first request isn't seen until the cache expires: prices change daily."""
    before = client.get("/api/portfolio?range=1W").json()["end_cents"]
    deps.repos.price_history.put_point("sv03.5-199", TODAY.isoformat(), 99999)
    assert client.get("/api/portfolio?range=1W").json()["end_cents"] == before
    client.app.state.history.clear()
    assert client.get("/api/portfolio?range=1W").json()["end_cents"] == 99999


def test_warm_history_loads_every_owned_card(client, deps, history):
    from pokemanager.web.app import warm_history
    deps.repos.inventory.add(InventoryItem("misty", "m1", "sv03.5-006", None, None, "2026-11-01T12:00:00Z"))
    warm_history(client.app).join()
    assert client.app.state.history.get_many(["sv03.5-199"]) and deps.repos.inventory.all_card_ids() == {"sv03.5-199", "sv03.5-006"}


def test_chart_header_follows_the_total_and_shows_the_market_move_apart(client, history):
    html = client.get("/").text
    assert 'id="chart-portfolio"' in html
    assert "d.total_change_cents, d.total_change_pct" in html and "d.day_total_change_cents" in html
    assert 'market-change" hidden' in html and "Market move" in html and "cards added" in html


def test_portfolio_filter_by_set_scopes_the_series_and_labels_it(client, deps, history):
    for i in range(60):
        deps.repos.price_history.put_point("sv03.5-006", (history + timedelta(days=i)).isoformat(), 2500)
    deps.repos.catalog.put_many([CatalogCard("sv08-057", "Pikachu", "sv08", "Surging Sparks", "57", 191, None)])
    for i in range(60):
        deps.repos.price_history.put_point("sv08-057", (history + timedelta(days=i)).isoformat(), 700)
    deps.repos.inventory.add(InventoryItem("ash", "i2", "sv03.5-006", None, None, "2026-11-01T12:00:00Z"))
    deps.repos.inventory.add(InventoryItem("ash", "i3", "sv08-057", None, None, "2026-11-01T12:00:00Z"))
    whole = client.get("/api/portfolio?range=1W").json()
    assert whole["end_cents"] == 10059 + 2500 + 700 and whole["scope"] is None
    d = client.get("/api/portfolio?range=1W&filter=set%3Asv03.5").json()
    assert d["end_cents"] == 10059 + 2500 and d["scope"] == "151 only"
    assert d["ranges"]["All"]["end_cents"] == 10059 + 2500 and d["ranges"]["All"]["scope"] == "151 only"
    d = client.get("/api/portfolio?range=1W&filter=series%3Aother").json()
    assert d["end_cents"] == 10059 + 2500 + 700 and d["scope"] == "Other sets series only"
    assert client.get("/api/portfolio?range=1W&filter=set%3Anope").json()["end_cents"] == whole["end_cents"]


def test_portfolio_filter_with_no_history_is_empty(client, deps, history):
    deps.repos.inventory.add(InventoryItem("ash", "i2", "sv03.5-025", None, None, "2026-11-01T12:00:00Z"))
    d = client.get("/api/portfolio?range=1W&filter=set%3Asv03.5").json()
    assert d["end_cents"] == 10059  # the Pikachu has no history and adds nothing
    deps.repos.catalog.put_many([CatalogCard("sv08-057", "Pikachu", "sv08", "Surging Sparks", "57", 191, None)])
    deps.repos.inventory.add(InventoryItem("ash", "i3", "sv08-057", None, None, "2026-11-01T12:00:00Z"))
    d = client.get("/api/portfolio?range=1W&filter=set%3Asv08").json()
    assert d["points"] == [] and d["end_cents"] is None and d["scope"] == "Surging Sparks only"
    assert d["ranges"]["1M"]["points"] == []
