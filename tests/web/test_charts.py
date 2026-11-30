from datetime import date, timedelta

import pytest

from pokemanager.models import InventoryItem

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
