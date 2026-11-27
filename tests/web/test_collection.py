def test_collection_shows_total(client, seeded):
    t = client.get("/").text
    assert "$125.00" in t and "Charizard ex" in t and "https://img/199/high.png" in t


def test_collection_empty(client):
    assert "No cards yet" in client.get("/").text


def test_photo_links_last_an_hour(client, deps):
    from urllib.parse import parse_qs, urlparse

    from pokemanager.web.routes_collection import photo_url
    q = parse_qs(urlparse(photo_url(deps, "photos/ash/u1/front.jpg")).query)
    if "X-Amz-Expires" in q:
        assert q["X-Amz-Expires"] == ["3600"]
    else:
        import time
        assert int(q["Expires"][0]) - time.time() > 3000
