from pokemanager.models import Upload


def test_uploads_list_is_per_user_newest_first(repos):
    repos.uploads.create("ash", "u1")
    repos.uploads.create("ash", "u2")
    repos.uploads.create("misty", "m1")
    repos.uploads.table.update_item(Key={"user_sub": "ash", "upload_id": "u1"},
                                    UpdateExpression="SET created_at = :t", ExpressionAttributeValues={":t": 100})
    rows = repos.uploads.list("ash")
    assert [u.upload_id for u in rows] == ["u2", "u1"] and all(isinstance(u, Upload) for u in rows)


def test_uploads_list_empty(repos):
    assert repos.uploads.list("nobody") == []


def test_decisions_recent_newest_first_and_limited(repos):
    for ts in (10, 30, 20):
        repos.decisions.record({"user_sub": "ash", "ts": ts, "tool": "get_prices", "decision": "allow"})
    repos.decisions.record({"user_sub": "misty", "ts": 40, "tool": "get_prices", "decision": "allow"})
    repos.decisions.stash("k", {"x": 1}, now=50)
    assert [r["ts"] for r in repos.decisions.recent("ash")] == [30, 20, 10]
    assert [r["ts"] for r in repos.decisions.recent("ash", limit=2)] == [30, 20]
