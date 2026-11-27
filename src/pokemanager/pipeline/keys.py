"""S3 key layout: photos/{user_sub}/{upload_id}/{front.jpg|back.jpg|manifest.json}."""
import re
from typing import Literal

PhotoName = Literal["front.jpg", "back.jpg", "manifest.json"]
_MANIFEST = re.compile(r"^photos/([^/]+)/([^/]+)/manifest\.json$")


def photo_key(user_sub: str, upload_id: str, name: PhotoName) -> str:
    return f"photos/{user_sub}/{upload_id}/{name}"


def parse_manifest_key(key: str) -> tuple[str, str]:
    m = _MANIFEST.match(key or "")
    if not m:
        raise ValueError(f"not a manifest key: {key!r}")
    return m.group(1), m.group(2)
