from pathlib import Path

import httpx
import pytest

from pokemanager.frontpage.feeds import FEEDS, FeedError, fetch_news, merge_news, parse_rss, pick_drops

FIX = Path(__file__).parents[1] / "fixtures"


def read(name):
    return (FIX / name).read_bytes()


def test_parse_rss_google_source_tag():
    items = parse_rss(read("google_news.xml"), "Google News")
    assert items[0]["source"] == "PokeBeach"
    assert items[0]["url"].startswith("https://")
    assert items[0]["published"].endswith("+00:00")


def test_parse_rss_default_source():
    assert parse_rss(read("pokemonblog.xml"), "PokemonBlog")[0]["source"] == "PokemonBlog"


def test_parse_rss_strips_html():
    titles = [i["title"] for i in parse_rss(read("google_news.xml"), "G")]
    assert all("<" not in t and "&lt;" not in t and "&amp;" not in t for t in titles)
    assert titles[0].startswith("Ascended Heroes prerelease")


def test_parse_rss_bad_xml_raises():
    with pytest.raises(FeedError):
        parse_rss(b"<html>nope", "x")


def test_merge_news_dedupes_and_sorts():
    out = merge_news(parse_rss(read("google_news.xml"), "G"), parse_rss(read("pokemonblog.xml"), "PokemonBlog"))
    assert len({i["title"].casefold() for i in out}) == len(out) == 5
    assert [i["published"] for i in out] == sorted((i["published"] for i in out), reverse=True)


def test_merge_news_limit():
    items = [{"title": f"t{i}", "published": f"2026-11-{i + 1:02d}T00:00:00+00:00"} for i in range(20)]
    assert len(merge_news(items)) == 12


def test_pick_drops_matches_keywords():
    news = [{"title": "Prismatic restock hits stores", "published": "2026-12-01T00:00:00+00:00"},
            {"title": "Player wins regional", "published": "2026-12-01T00:00:00+00:00"},
            {"title": "Dropped frames in new game", "published": "2026-12-01T00:00:00+00:00"}]
    assert [d["title"] for d in pick_drops(news)] == ["Prismatic restock hits stores"]


def _client(status_for):
    def handler(req):
        url = str(req.url)
        status = status_for(url)
        body = read("pokemonblog.xml") if "pokemonblog" in url else read("google_news.xml")
        return httpx.Response(status, content=body if status == 200 else b"err")
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_fetch_news_one_feed_down_still_returns():
    out = fetch_news(_client(lambda u: 500 if "pokemonblog" in u else 200))
    assert out and all(i["source"] != "PokemonBlog" for i in out)


def test_fetch_news_all_down_raises():
    with pytest.raises(FeedError):
        fetch_news(_client(lambda u: 500))


def test_feeds_are_the_spec_urls():
    assert [u for u, _ in FEEDS] == ["https://news.google.com/rss/search?q=pokemon+tcg&hl=en-US&gl=US&ceid=US:en",
                                     "https://pokemonblog.com/feed/"]


def test_fetch_news_logs_which_feed_failed(caplog):
    fetch_news(_client(lambda u: 500 if "google" in u else 200))
    assert "news.google.com" in caplog.text and "HTTPStatusError" in caplog.text
