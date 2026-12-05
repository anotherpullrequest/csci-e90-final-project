from itertools import pairwise

from pokemanager.models import CatalogCard, GradeEstimate, GradingResult, SubScore, Upload
from pokemanager.web.live_history import describe_decision, describe_upload, history_rows, replay_steps


def _set(repos, upload_id, **fields):
    names = {f"#{k}": k for k in fields}
    repos.uploads.table.update_item(
        Key={"user_sub": "ash", "upload_id": upload_id},
        UpdateExpression="SET " + ", ".join(f"#{k} = :{k}" for k in fields),
        ExpressionAttributeNames=names, ExpressionAttributeValues={f":{k}": v for k, v in fields.items()})


def test_history_merges_uploads_and_decisions_newest_first(repos):
    repos.catalog.put_many([CatalogCard("c1", "Charizard", "base1", "Base Set", "4", 102, None)])
    repos.uploads.create("ash", "u1")
    _set(repos, "u1", created_at=200, status="ready", best_card_id="c1")
    repos.decisions.record({"user_sub": "ash", "ts": 300, "tool": "buy_listing", "decision": "deny",
                            "rule_id": "confirm_large_purchase", "source": "agent",
                            "trusted_facts": {"listing_id": "L-42", "price_cents": 15000}})
    repos.decisions.record({"user_sub": "ash", "ts": 100, "tool": "get_inventory", "decision": "allow", "trusted_facts": {}})
    repos.decisions.record({"user_sub": "misty", "ts": 400, "tool": "get_inventory", "decision": "allow"})
    rows = history_rows(repos, "ash")
    assert [r["at"] for r in rows] == [300, 200, 100]
    assert rows[0]["lane"] == "gateway" and rows[0]["outcome"] == "DENY" and rows[0]["pill"] == "deny"
    assert rows[0]["title"] == "L-42 · $150.00" and "confirm-large-purchase" in rows[0]["did"]
    assert rows[1]["lane"] == "photo" and rows[1]["kind"] == "Upload" and rows[1]["title"] == "Charizard · Base Set 4/102"
    assert rows[2]["title"] == "Checked your collection" and "None" not in rows[2]["did"]
    assert all(r["steps"] for r in rows)


def test_upload_rows_in_flight_and_unmatched(repos):
    repos.uploads.create("ash", "u1")  # status uploaded
    repos.uploads.create("ash", "u2")
    repos.uploads.set_status("ash", "u2", "failed", error="no match")
    _set(repos, "u2", best_card_id="gone")
    rows = {r["id"]: r for r in history_rows(repos, "ash")}
    assert rows["u1"]["pill"] == "run" and rows["u1"]["outcome"] == "uploaded" and rows["u1"]["steps"] is None
    assert rows["u2"]["title"] == "unmatched photo" and rows["u2"]["did"] == "Could not match the photos · no match"


def _upload(status):
    return Upload("ash", "u", status, None, None, [], None, 1)


def test_describe_upload_ready_uses_grading_row():
    est = GradeEstimate("50/50", "55/45", SubScore(8, ""), SubScore(8, ""), SubScore(8, ""), SubScore(8, ""),
                        {8: 0.6}, 7, 9, 0.8)
    res = GradingResult(30000, 10000, 2500, 500, 17000, True)
    card = CatalogCard("c1", "Charizard", "base1", "Base Set", "4", 102, None)
    assert describe_upload(_upload("ready"), card, (est, res)) == \
        "Identified as Charizard · Base Set #4 · est. PSA 7–9 · worth grading: yes"
    assert describe_upload(_upload("ready"), card, None) == "Identified as Charizard · Base Set #4"
    assert describe_upload(_upload("ready"), None, None) == "Could not match the photos"
    assert describe_upload(_upload("confirmed"), card, None) == "Added to the collection as Charizard"
    assert describe_upload(_upload("grading"), card, None) == "Processing…"


def test_describe_decision_variants():
    assert describe_decision({"tool": "buy_listing", "decision": "allow", "source": "confirm",
                              "trusted_facts": {"price_cents": 15000}}) == "You confirmed · Buy $150.00 · allowed"
    assert describe_decision({"tool": "get_prices", "decision": "allow", "trusted_facts": {}}) == "Looked up prices · allowed"
    d = describe_decision({"tool": "return_order", "decision": "deny", "rule_id": "return_window", "trusted_facts": {}})
    assert d.startswith("Denied by return-window · ") and len(d) > len("Denied by return-window · ")
    assert describe_decision({"tool": "get_prices", "decision": "deny", "rule_id": "mystery", "trusted_facts": {}}) == \
        "Denied by mystery"
    assert describe_decision({"tool": "get_prices", "decision": "error", "trusted_facts": {}}) == "Looked up prices · didn't work"
    assert describe_decision({"tool": "admin_override", "decision": "approved", "source": "admin", "refund_cents": 4200}) == \
        "An admin approved your return exception · refund $42.00"


def test_admin_override_rows_are_not_replayable(repos):
    repos.decisions.record({"user_sub": "ash", "ts": 5, "tool": "admin_override", "decision": "declined", "source": "admin"})
    [r] = history_rows(repos, "ash")
    assert r["kind"] == "Admin review" and r["outcome"] == "DECLINED" and r["steps"] is None and r["pill"] == "muted"


def test_replay_steps_shapes():
    deny = replay_steps("gateway", "deny")
    assert deny[0][0] == 0 and "g-browser" in deny[0][1]
    assert any(st[1].get("cedar") == "deny" for st in deny) and not any(st[1].get("tool") == "on" for st in deny)
    allow = replay_steps("gateway", "allow")
    assert any(st[1].get("tool") == "on" for st in allow) and any(st[1].get("decisions") == "allow" for st in allow)
    photo = replay_steps("photo", "failed")
    assert any(st[1].get("ddb") == "deny" for st in photo) and any(st[1].get("eventbridge") == "est" for st in photo)
    assert all(a[0] <= b[0] for a, b in pairwise(photo))
    assert all(len(st) == 3 and isinstance(st[2], str) for st in photo)
    assert replay_steps("gateway", "deny") is not replay_steps("gateway", "deny")


def test_confirmed_upload_names_the_card_the_user_picked(repos):
    """After a failed or wrong match, Confirm writes the hand-picked card to the inventory; history must show that card."""
    from pokemanager.models import InventoryItem
    repos.catalog.put_many([CatalogCard("guess", "Charizard", "base1", "Base Set", "4", 102, None),
                            CatalogCard("picked", "Blastoise", "base1", "Base Set", "2", 102, None)])
    repos.uploads.create("ash", "u1")
    _set(repos, "u1", status="confirmed", best_card_id="guess")
    repos.inventory.add(InventoryItem("ash", "u1", "picked", None, None, "2026-12-05T00:00:00Z"))
    repos.uploads.create("ash", "u2")  # failed match, then picked by hand: no best_card_id at all
    _set(repos, "u2", status="confirmed")
    repos.inventory.add(InventoryItem("ash", "u2", "picked", None, None, "2026-12-05T00:00:00Z"))
    rows = {r["id"]: r for r in history_rows(repos, "ash")}
    assert rows["u1"]["title"] == "Blastoise · Base Set 2/102" and rows["u1"]["did"] == "Added to the collection as Blastoise"
    assert rows["u2"]["title"] == "Blastoise · Base Set 2/102" and rows["u2"]["did"] == "Added to the collection as Blastoise"
