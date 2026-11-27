import pytest

from pokemanager.pipeline.keys import parse_manifest_key, photo_key


def test_photo_key():
    assert photo_key("abc", "u1", "front.jpg") == "photos/abc/u1/front.jpg"


def test_parse_manifest_key():
    assert parse_manifest_key("photos/abc/u1/manifest.json") == ("abc", "u1")
    for bad in ("photos/abc/u1/front.jpg", "photos/abc/manifest.json", "other/abc/u1/manifest.json",
                "photos/a/b/c/manifest.json"):
        with pytest.raises(ValueError):
            parse_manifest_key(bad)
