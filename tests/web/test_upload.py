from tests.web.conftest import decode_policy


def test_presign_conditions(client, deps):
    body = client.post("/uploads").json()
    front = body["posts"]["front.jpg"]
    assert front["fields"]["key"] == f"photos/ash/{body['upload_id']}/front.jpg"
    conditions = decode_policy(front)["conditions"]
    assert ["content-length-range", 1, 10485760] in conditions
    assert {"Content-Type": "image/jpeg"} in conditions
    manifest = decode_policy(body["posts"]["manifest.json"])["conditions"]
    assert ["content-length-range", 1, 1024] in manifest and {"Content-Type": "application/json"} in manifest
    assert deps.repos.uploads.get("ash", body["upload_id"]).status == "uploaded"


def test_presign_png_and_rejects_other_types(client):
    body = client.post("/uploads", json={"front": "image/png"}).json()
    assert {"Content-Type": "image/png"} in decode_policy(body["posts"]["front.jpg"])["conditions"]
    assert client.post("/uploads", json={"front": "image/gif"}).status_code == 400


def test_other_users_upload_is_404(client, misty_upload):
    assert client.get(f"/uploads/{misty_upload}/status").status_code == 404
    assert client.post(f"/uploads/{misty_upload}/confirm", data={"card_id": "sv03.5-199"}).status_code == 404


def test_status_processing_polls(client, deps):
    deps.repos.uploads.create("ash", "p1")
    t = client.get("/uploads/p1/status").text
    assert 'hx-trigger="every 2s"' in t


def test_status_ready_renders_match_and_stops_polling(client, ready_upload):
    t = client.get(f"/uploads/{ready_upload}/status").text
    assert "Looks like: Charizard ex · 151 · 199/165" in t and "Confirm" in t
    assert "sv03.5-006" in t and "every 2s" not in t


def test_status_failed_shows_error(client, deps):
    deps.repos.uploads.create("ash", "f1")
    deps.repos.uploads.set_status("ash", "f1", "failed", error="ImageError: could not decode image")
    t = client.get("/uploads/f1/status").text
    assert "could not decode image" in t and "Try again" in t and "every 2s" not in t


def test_confirm_best_adds_item(client, deps, ready_upload):
    r = client.post(f"/uploads/{ready_upload}/confirm", data={"card_id": "sv03.5-199"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == f"/cards/{ready_upload}"
    item = deps.repos.inventory.get("ash", ready_upload)
    assert item.card_id == "sv03.5-199" and item.front_key == f"photos/ash/{ready_upload}/front.jpg"
    assert deps.repos.uploads.get("ash", ready_upload).status == "confirmed"
    assert deps.repos.grading.get("ash", ready_upload)[1].est_gain_cents == 9000


def test_confirm_with_alternative_recomputes_math(client, deps, ready_upload):
    client.post(f"/uploads/{ready_upload}/confirm", data={"card_id": "sv03.5-006"}, follow_redirects=False)
    res = deps.repos.grading.get("ash", ready_upload)[1]
    assert res.raw_cents == 2500 and res.expected_graded_cents == 4000 and res.est_gain_cents == -2000


def test_confirm_card_without_prices_clears_math(client, deps, ready_upload):
    client.post(f"/uploads/{ready_upload}/confirm", data={"card_id": "sv03.5-025"}, follow_redirects=False)
    assert deps.repos.grading.get("ash", ready_upload)[1] is None


def test_confirm_unknown_card_is_400(client, ready_upload):
    assert client.post(f"/uploads/{ready_upload}/confirm", data={"card_id": "nope"}).status_code == 400


def test_confirm_twice_is_409(client, ready_upload):
    client.post(f"/uploads/{ready_upload}/confirm", data={"card_id": "sv03.5-199"}, follow_redirects=False)
    assert client.post(f"/uploads/{ready_upload}/confirm", data={"card_id": "sv03.5-199"}).status_code == 409


def test_catalog_search_partial(client):
    t = client.get("/catalog/search", params={"q": "pika", "upload_id": "u1"}).text
    assert "Pikachu" in t and 'action="/uploads/u1/confirm"' in t


def test_add_page(client):
    assert 'id="upload-form"' in client.get("/add").text


def test_stale_processing_upload_becomes_failed(client, deps, monkeypatch):
    from pokemanager.repos import tables
    from pokemanager.web import routes_upload
    now = 1_800_000_000
    monkeypatch.setattr(tables.time, "time", lambda: now)
    deps.repos.uploads.create("ash", "s1")
    monkeypatch.setattr(routes_upload.time, "time", lambda: now + 361)
    t = client.get("/uploads/s1/status").text
    assert "every 2s" not in t and "took too long" in t
    assert deps.repos.uploads.get("ash", "s1").status == "failed"


def test_failed_upload_offers_catalog_search(client, deps):
    deps.repos.uploads.create("ash", "f2")
    deps.repos.uploads.set_status("ash", "f2", "failed", error="VisionError: x")
    assert 'hx-get="/catalog/search"' in client.get("/uploads/f2/status").text


def test_status_carries_data_attribute_and_next(client, deps, ready_upload):
    t = client.get(f"/uploads/{ready_upload}/status?next=live").text
    assert 'data-upload-status="ready"' in t
    assert f'hx-post="/uploads/{ready_upload}/confirm"' in t and 'hx-target="#status"' in t
    assert '<input type="hidden" name="next" value="live">' in t
    plain = client.get(f"/uploads/{ready_upload}/status").text
    assert 'data-upload-status="ready"' in plain and "hx-post" not in plain and 'name="next"' not in plain


def test_status_processing_keeps_next_on_poll_and_failed_links_back_to_live(client, deps):
    deps.repos.uploads.create("ash", "p2")
    assert 'hx-get="/uploads/p2/status?next=live"' in client.get("/uploads/p2/status?next=live").text
    deps.repos.uploads.set_status("ash", "p2", "failed", error="x")
    t = client.get("/uploads/p2/status?next=live").text
    assert 'href="/live"' in t and '"next": "live"' in t


def test_catalog_search_results_keep_next(client):
    t = client.get("/catalog/search?q=Pika&upload_id=u9&next=live").text
    assert 'hx-post="/uploads/u9/confirm"' in t and '<input type="hidden" name="next" value="live">' in t
    assert "hx-post" not in client.get("/catalog/search?q=Pika&upload_id=u9").text


def test_confirm_with_next_live_stays_in_place(client, deps, ready_upload):
    r = client.post(f"/uploads/{ready_upload}/confirm", data={"card_id": "sv03.5-199", "next": "live"},
                    follow_redirects=False)
    assert r.status_code == 200 and 'data-upload-status="confirmed"' in r.text and f"/cards/{ready_upload}" in r.text
    assert deps.repos.uploads.get("ash", ready_upload).status == "confirmed"


def test_add_page_includes_shared_form_and_live_link(client):
    t = client.get("/add").text
    assert 'id="upload-form"' in t and 'href="/live"' in t and "pm:upload" in t
