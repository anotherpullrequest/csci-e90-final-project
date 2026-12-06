"""The chat's reply renderer is JavaScript (templates/_chat_md_js.html); these run it under node when node is there."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

JS = Path(__file__).resolve().parents[2] / "src/pokemanager/web/templates/_chat_md_js.html"
NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="node is not installed")


def run(fn: str, text: str) -> str:
    script = JS.read_text() + f"\nprocess.stdout.write({fn}(JSON.parse(process.argv[1])));"
    return subprocess.run([NODE, "-e", script, json.dumps(text)], check=True, capture_output=True, text=True).stdout


def test_listing_and_order_ids_become_links():
    out = run("renderMarkdown", "Buy L-FAIR150, L-003, L-INJECT-1 or L-U-1a2b3c4d; see order SO-RECENT and SO-BOB-1.")
    assert '<a href="/marketplace?q=L-FAIR150#listing-L-FAIR150" target="_blank" rel="noopener">L-FAIR150</a>' in out
    assert '<a href="/orders#order-SO-RECENT" target="_blank" rel="noopener">SO-RECENT</a>' in out
    for i in ("L-003", "L-INJECT-1", "L-U-1a2b3c4d", "SO-BOB-1"):
        assert f">{i}</a>" in out


def test_plain_words_are_not_ids():
    out = run("renderMarkdown", "An L-shaped est_gain_cents value")
    assert "<a" not in out and "est_gain_cents" in out


def test_html_is_escaped_not_rendered():
    out = run("renderMarkdown", "<b>x</b> & \"y\" <script>alert(1)</script>")
    assert "<b>" not in out and "<script>" not in out
    assert "&lt;b&gt;x&lt;/b&gt; &amp; &quot;y&quot;" in out


def test_inline_formatting():
    out = run("renderMarkdown", "**Pikachu** is *hot*; id `L-003` stays code")
    assert "<strong>Pikachu</strong>" in out and "<em>hot</em>" in out
    assert "<code>L-003</code>" in out and "marketplace" not in out


def test_markdown_links_only_http_or_site_relative():
    out = run("renderMarkdown", "[site](https://example.com/x) [here](/marketplace) [bad](javascript:alert(1))")
    assert '<a href="https://example.com/x" target="_blank" rel="noopener">site</a>' in out
    assert '<a href="/marketplace" target="_blank" rel="noopener">here</a>' in out
    assert "[bad](javascript:alert(1))" in out and 'href="javascript' not in out


def test_table():
    out = run("renderMarkdown", "| Card | Price |\n|------|-------|\n| L-003 | $1.17 |\n| Lapras | $3.19 |")
    assert out.startswith('<div class="md-table"><table><thead><tr><th>Card</th><th>Price</th></tr></thead><tbody>')
    assert "<td><a href=\"/marketplace?q=L-003#listing-L-003\"" in out and "<td>$3.19</td>" in out
    assert out.count("<tr>") == 3


def test_lists_headings_and_paragraphs():
    out = run("renderMarkdown", "### Picks\n- **Chandelure** $1.17\n- Lapras\n\n1. first\n2. second\n\nline a\nline b\n\n---\nend")
    assert '<p class="md-h">Picks</p>' in out
    assert "<ul><li><strong>Chandelure</strong> $1.17</li><li>Lapras</li></ul>" in out
    assert "<ol><li>first</li><li>second</li></ol>" in out
    assert "<p>line a<br>line b</p><hr><p>end</p>" in out


def test_link_ids_for_user_messages():
    assert run("linkIds", "Buy listing L-FAIR150.") == (
        'Buy listing <a href="/marketplace?q=L-FAIR150#listing-L-FAIR150" target="_blank" rel="noopener">L-FAIR150</a>.')
