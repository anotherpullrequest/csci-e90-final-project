"""RSS news for the front page: parse, merge, and pick the 'coming soon' drops."""
import html
import logging
import re
import xml.etree.ElementTree as ET
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime

import httpx

log = logging.getLogger(__name__)
UA = {"User-Agent": "PokeManagerDemo/1.0"}
FEEDS = [
    ("https://news.google.com/rss/search?q=pokemon+tcg&hl=en-US&gl=US&ceid=US:en", "Google News"),
    ("https://pokemonblog.com/feed/", "PokemonBlog"),
]
DROPS = re.compile(r"\b(release|releases|prerelease|pre-release|restock|launch|coming|preorder|pre-order|drop)\b",
                   re.IGNORECASE)
_TAG = re.compile(r"<[^>]+>")


class FeedError(Exception):
    """A feed could not be fetched or parsed."""


def _clean(text: str) -> str:
    # Titles may arrive entity-encoded twice (&amp;lt;b&amp;gt;): unescape, strip tags, unescape again.
    once = _TAG.sub("", html.unescape(text or ""))
    return " ".join(_TAG.sub("", html.unescape(once)).split())


def _date(text: str | None) -> str:
    try:
        d = parsedate_to_datetime(text or "")
        d = d.replace(tzinfo=UTC) if d.tzinfo is None else d.astimezone(UTC)
    except (TypeError, ValueError):
        d = datetime(1970, 1, 1, tzinfo=UTC)
    return d.isoformat()


def parse_rss(xml: bytes, default_source: str) -> list[dict]:
    try:
        root = ET.fromstring(xml)  # stdlib parser: no external entities
    except ET.ParseError as e:
        raise FeedError(f"bad feed: {e}") from e
    out = []
    for item in root.iter("item"):
        title, url = _clean(item.findtext("title")), (item.findtext("link") or "").strip()
        if not title or not url.startswith(("https://", "http://")):
            continue
        source = _clean(item.findtext("source")) or default_source
        suffix = f" - {source}"
        title = title.removesuffix(suffix)  # Google News appends " - Publisher"
        out.append({"title": title, "url": url, "source": source, "published": _date(item.findtext("pubDate"))})
    return out


def merge_news(*lists: list[dict], limit: int = 12) -> list[dict]:
    seen, out = set(), []
    for item in sorted((i for lst in lists for i in lst), key=lambda i: i["published"], reverse=True):
        key = item["title"].casefold()
        if key not in seen:
            seen.add(key)
            out.append(item)
    return out[:limit]


def pick_drops(news: list[dict], limit: int = 6) -> list[dict]:
    return [i for i in news if DROPS.search(i["title"])][:limit]


def fetch_news(client: httpx.Client) -> list[dict]:
    """News from every feed that works; FeedError only if all fail."""
    lists = []
    for url, source in FEEDS:
        try:
            r = client.get(url, headers=UA, timeout=15, follow_redirects=True)
            r.raise_for_status()
            lists.append(parse_rss(r.content, source))
        except (httpx.HTTPError, FeedError) as e:
            log.warning("feed failed url=%s error=%s", url, type(e).__name__)
            continue
    if not lists:
        raise FeedError("every feed failed")
    return merge_news(*lists, limit=50)
