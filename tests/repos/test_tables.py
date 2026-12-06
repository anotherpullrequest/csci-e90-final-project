from pokemanager.models import CardPrices, CatalogCard, GradingResult, IdentifyResult, InventoryItem
from pokemanager.repos import tables
from tests.fakes import estimate


def cc(card_id, name, set_id, local_id):
    return CatalogCard(card_id, name, set_id, "Set " + set_id, local_id, 165, None)


def item(user, item_id, card_id="sv03.5-199"):
    return InventoryItem(user, item_id, card_id, f"photos/{user}/{item_id}/front.jpg", None, "2026-11-27T00:00:00Z")


def test_catalog_roundtrip_and_search(repos):
    repos.catalog.put_many([cc("sv03.5-199", "Charizard ex", "sv03.5", "199"), cc("sv03.5-25", "Pikachu", "sv03.5", "25")])
    assert repos.catalog.get("sv03.5-25") == cc("sv03.5-25", "Pikachu", "sv03.5", "25")
    assert repos.catalog.get("nope") is None
    assert [c.card_id for c in repos.catalog.search("chariz")] == ["sv03.5-199"]
    assert len(repos.catalog.all_cards()) == 2


def test_catalog_by_local_id(repos):
    repos.catalog.put_many([cc("sv03.5-199", "Charizard ex", "sv03.5", "199"), cc("sv04-199", "Other", "sv04", "199"),
                            cc("sv03.5-25", "Pikachu", "sv03.5", "25")])
    assert sorted(c.card_id for c in repos.catalog.by_local_id("199")) == ["sv03.5-199", "sv04-199"]


def test_prices_roundtrip_int_keys(repos):
    repos.prices.put(CardPrices("sv03.5-199", 10000, {10: 60000, 9: 30000}))
    assert repos.prices.get("sv03.5-199") == CardPrices("sv03.5-199", 10000, {10: 60000, 9: 30000})
    assert repos.prices.get("missing") is None


def test_uploads_lifecycle(repos):
    u = repos.uploads.create("ash", "u1")
    assert u.status == "uploaded" and u.identify is None and u.alternative_ids == []
    ident = IdentifyResult("Charizard ex", "151", "199/165", "full art", 0.92)
    repos.uploads.save_identify("ash", "u1", ident, "sv03.5-199", ["sv04-199"])
    repos.uploads.set_status("ash", "u1", "failed", error="boom")
    got = repos.uploads.get("ash", "u1")
    assert got.identify == ident and got.best_card_id == "sv03.5-199" and got.alternative_ids == ["sv04-199"]
    assert got.status == "failed" and got.error == "boom"
    assert repos.uploads.get("misty", "u1") is None


def test_inventory_list_is_per_user(repos):
    repos.inventory.add(item("ash", "u1"))
    repos.inventory.add(item("misty", "u2"))
    assert [i.item_id for i in repos.inventory.list("ash")] == ["u1"]
    assert repos.inventory.get("ash", "u1") == item("ash", "u1")
    assert repos.inventory.get("ash", "u2") is None


def test_grading_roundtrip_preserves_probabilities(repos):
    est = estimate({9: 0.5, 8: 0.5})
    res = GradingResult(22500, 10000, 2500, 1000, 9000, True)
    repos.grading.put("ash", "u1", est, res)
    got_est, got_res = repos.grading.get("ash", "u1")
    assert got_est == est and got_res == res
    repos.grading.put("ash", "u2", est, None)
    assert repos.grading.get("ash", "u2") == (est, None)
    assert repos.grading.get("misty", "u1") is None


def test_session_roundtrip_and_delete(repos):
    sid = repos.sessions.create({"sub": "ash", "email": "ash@example.com"})
    assert len(sid) >= 40
    assert repos.sessions.get(sid)["sub"] == "ash"
    repos.sessions.delete(sid)
    assert repos.sessions.get(sid) is None


def test_session_expired_returns_none(repos, monkeypatch):
    now = 1_800_000_000
    monkeypatch.setattr(tables.time, "time", lambda: now)
    sid = repos.sessions.create({"sub": "ash"}, ttl_seconds=60)
    monkeypatch.setattr(tables.time, "time", lambda: now + 61)
    assert repos.sessions.get(sid) is None


def test_catalog_roundtrip_keeps_series(repos):
    from pokemanager.models import CatalogCard
    a = CatalogCard("30th-001", "Pikachu", "30th", "30th Celebration", "1", 128, None, "me", "Mega Evolution", "2026-09-16")
    b = CatalogCard("x-1", "Old", "x", "Old set", "1", 10, None)
    repos.catalog.put_many([a, b])
    assert repos.catalog.get("30th-001") == a and repos.catalog.get("x-1") == b


def test_inventory_delete(repos):
    from pokemanager.models import InventoryItem
    for i in ("a", "b"):
        repos.inventory.add(InventoryItem("u", i, "c", None, None, "2026-11-01T00:00:00Z"))
    repos.inventory.delete("u", "a")
    assert [i.item_id for i in repos.inventory.list("u")] == ["b"]


def test_catalog_get_many(repos):
    from pokemanager.models import CatalogCard
    repos.catalog.put_many([CatalogCard("x1", "A", "s", "S", "1", 2, None), CatalogCard("x2", "B", "s", "S", "2", 2, None)])
    got = repos.catalog.get_many(["x1", "x2", "missing"])
    assert set(got) == {"x1", "x2"} and got["x2"].name == "B"
    assert repos.catalog.get_many([]) == {}
