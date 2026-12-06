from pokemanager.models import User
from pokemanager.web.auth import current_user, optional_user


def test_about_public_with_sections(client_no_auth):
    r = client_no_auth.get("/about")
    assert r.status_code == 200
    assert "Co-authored with Claude Code, mostly on Claude Opus 5.5" in r.text
    for heading in ("The project", "From proposal to PokeManager", "Architecture", "References", "How Claude was used"):
        assert heading in r.text
    assert 'href="/architecture"' in r.text
    for ref in ("tcgcollector.com", "pkmn.gg", "tcgdex", "openstreetmap"):
        assert ref in r.text.lower()


def test_about_never_mentions_guardian(client_no_auth):
    assert "guardian" not in client_no_auth.get("/about").text.lower()


def test_nav_has_about_link_for_everyone(app, client_no_auth, client):
    assert 'href="/about"' in client_no_auth.get("/").text
    assert 'href="/about"' in client.get("/news").text
    boss = User("adm", "admin@example.com", "admin")
    app.dependency_overrides[current_user] = lambda: boss
    app.dependency_overrides[optional_user] = lambda: boss
    assert 'href="/about"' in client.get("/architecture").text
