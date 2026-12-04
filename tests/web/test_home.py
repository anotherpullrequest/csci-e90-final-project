from datetime import UTC, datetime, timedelta

import pytest

from pokemanager.frontpage.shops import ShopsError
from pokemanager.web import routes_home
from pokemanager.web.routes_home import ago, top_cards

NOW = 1764633600


@pytest.fixture(autouse=True)
def _reset():
    routes_home._TOP.clear()
    routes_home._HITS.clear()


def _fill(repos):
    repos.frontpage.put("news", [{"title": "Big News", "url": "https://x/1", "source": "PokemonBlog",
                                  "published": "2026-12-01T00:00:00+00:00"}], NOW)
    repos.frontpage.put("drops", [{"title": "Set releases Friday", "url": "https://x/2", "source": "G",
                                   "published": "2026-12-01T00:00:00+00:00"}], NOW)
    repos.frontpage.put("shops#boston", [{"name": "Comic Stop", "distance_km": 1.2, "address": "5 Main St",
                                          "osm_url": "https://www.openstreetmap.org/node/1"}], NOW)


def test_landing_shows_news_drops_shops_and_cards(client_no_auth, deps):
    _fill(deps.repos)
    html = client_no_auth.get("/").text
    for s in ("Big News", "Set releases Friday", "Comic Stop", "https://img/199/high.png", 'rel="noopener"',
              "Use my location", "Card shops near Boston", "https://www.openstreetmap.org/node/1"):
        assert s in html, s


def test_landing_escapes_titles(client_no_auth, deps):
    deps.repos.frontpage.put("news", [{"title": "<script>x</script>", "url": "https://x/1", "source": "s",
                                       "published": "2026-12-01T00:00:00+00:00"}], NOW)
    assert "<script>x</script>" not in client_no_auth.get("/").text


def test_landing_rejects_non_http_links(client_no_auth, deps):
    deps.repos.frontpage.put("news", [{"title": "Bad", "url": "javascript:alert(1)", "source": "s",
                                       "published": "2026-12-01T00:00:00+00:00"}], NOW)
    assert "javascript:alert" not in client_no_auth.get("/").text


def test_landing_empty_state(client_no_auth):
    r = client_no_auth.get("/")
    assert r.status_code == 200 and "News is on its way" in r.text


def test_signed_in_news_page(client, deps):
    _fill(deps.repos)
    r = client.get("/news")
    assert r.status_code == 200 and "Big News" in r.text


def test_top_cards_skips_cards_without_image(deps):
    assert [c.card_id for c in top_cards(deps.repos)] == ["sv03.5-199", "sv03.5-006"]


def test_nearby_returns_fragment(client_no_auth, monkeypatch):
    seen = {}

    def fake(lat, lon, client, **kw):
        seen.update(lat=lat, lon=lon, **kw)
        return [{"name": "Close Cards", "distance_km": 0.4, "address": "", "osm_url": "https://www.openstreetmap.org/node/9"}]
    monkeypatch.setattr(routes_home, "shops_near", fake)
    r = client_no_auth.get("/nearby?lat=42.3612345&lon=-71.0598765")
    assert r.status_code == 200 and "Close Cards" in r.text and "near you" in r.text
    assert (seen["lat"], seen["lon"], seen["timeout"]) == (42.36, -71.06, 12)


@pytest.mark.parametrize("q", ["lat=abc&lon=1", "lat=95&lon=0", "lat=0&lon=181", "lat=nan&lon=0", "lat=1"])
def test_nearby_rejects_bad_coords(client_no_auth, monkeypatch, q):
    monkeypatch.setattr(routes_home, "shops_near", lambda *a, **k: pytest.fail("called"))
    r = client_no_auth.get(f"/nearby?{q}")
    assert r.status_code == 200 and "look right" in r.text  # htmx 1.9 only swaps 2xx, so errors are 200 fragments


def test_nearby_failure_keeps_boston_note(client_no_auth, monkeypatch):
    def boom(*a, **k):
        raise ShopsError("busy")
    monkeypatch.setattr(routes_home, "shops_near", boom)
    r = client_no_auth.get("/nearby?lat=40&lon=-70")
    assert r.status_code == 200 and "reach the map service" in r.text and "Boston" in r.text


def test_nearby_rate_limited(client_no_auth, monkeypatch):
    monkeypatch.setattr(routes_home, "shops_near", lambda *a, **k: [])
    codes = [client_no_auth.get("/nearby?lat=40&lon=-70", headers={"X-Forwarded-For": "1.1.1.1, 9.9.9.9"}).status_code
             for _ in range(31)]
    assert codes == [200] * 31
    r = client_no_auth.get("/nearby?lat=40&lon=-70", headers={"X-Forwarded-For": "9.9.9.9"})
    assert "Too many lookups" in r.text
    assert client_no_auth.get("/nearby?lat=40&lon=-70", headers={"X-Forwarded-For": "8.8.8.8"}).status_code == 200


def test_ago_filter():
    now = datetime(2026, 12, 2, 12, tzinfo=UTC)
    assert ago((now - timedelta(seconds=30)).isoformat(), now) == "just now"
    assert ago((now - timedelta(hours=5)).isoformat(), now) == "5 hours ago"
    assert ago((now - timedelta(days=3)).isoformat(), now) == "3 days ago"
    assert ago((now - timedelta(hours=1)).isoformat(), now) == "1 hour ago"
    assert ago("garbage", now) == ""


def test_card_strip_hides_broken_images(client_no_auth):
    html = client_no_auth.get("/").text
    assert 'onerror="this.remove()"' in html


def test_top_cards_default_has_spares():
    import inspect
    assert inspect.signature(top_cards).parameters["n"].default == 12


def test_landing_order_and_single_sign_in(client_no_auth):
    html = client_no_auth.get("/").text
    assert html.index("Identify from a photo") < html.index('class="card-strip"') < html.index("Latest Pokémon news")
    assert "hero-btn" not in html and "openSignin()" not in html


def test_accent_is_blue(client_no_auth):
    html = client_no_auth.get("/").text
    assert "--accent:#2563eb" in html and "--accent:#d62e2e" not in html


def test_card_strip_has_title_and_names(client_no_auth):
    html = client_no_auth.get("/").text
    assert "Most valuable cards right now" in html
    assert html.index("Most valuable cards right now") < html.index('class="card-strip"')
    assert 'title="' in html[html.index('class="card-strip"'):]
