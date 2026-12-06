import re


def test_every_page_has_theme_toggle_and_dark_tokens(client, client_no_auth, seeded):
    for page in (client_no_auth.get("/").text, client.get("/").text):
        assert 'id="theme-toggle"' in page
        assert "prefers-color-scheme: dark" in page and ':root[data-theme="dark"]' in page
        assert ':root:not([data-theme="light"])' in page
        # the saved choice is applied in <head>, before the body paints
        head = page.split("</head>")[0]
        assert "localStorage" in head and "data-theme" in head


def test_no_hard_coded_colors_outside_tokens(client, seeded):
    page = client.get("/").text
    style = re.search(r"<style>(.*?)</style>", page, re.S).group(1)
    rules = re.sub(r":root[^{]*\{[^}]*\}", "", style)  # drop the token blocks
    rules = re.sub(r"@media[^{]*\{\s*", "", rules)
    assert not re.findall(r"#[0-9a-fA-F]{3,6}\b", rules.replace("#fff", ""))


def test_dark_buttons_use_readable_text_token(client, seeded):
    page = client.get("/").text
    assert re.search(r'\[data-theme="dark"\]\s*\{[^}]*--on-accent:\s*#[0-9a-fA-F]{3,6}', page)
    assert re.search(r"\.btn \{[^}]*color:var\(--on-accent\)", page)


def test_inline_scripts_have_balanced_braces(client_no_auth, client):
    """A stray brace once broke the whole header script: no sign-in focus, no theme toggle, no chart redraw."""
    import re
    for page in (client_no_auth.get("/architecture").text, client.get("/").text):
        for body in re.findall(r"<script>([\s\S]*?)</script>", page):
            assert body.count("{") == body.count("}"), body[:120]
