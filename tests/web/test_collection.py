def test_collection_shows_total(client, seeded):
    t = client.get("/").text
    assert "$125.00" in t and "Charizard ex" in t and "https://img/199/high.png" in t


def test_collection_empty(client):
    assert "No cards yet" in client.get("/").text
