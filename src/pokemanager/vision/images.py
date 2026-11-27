"""Normalize phone photos before sending them to Bedrock."""
import io

from PIL import Image, ImageOps, UnidentifiedImageError


class ImageError(ValueError):
    pass


def prepare_image(raw: bytes, max_side: int = 1568) -> bytes:
    try:
        img = Image.open(io.BytesIO(raw))
        img = ImageOps.exif_transpose(img).convert("RGB")
    except (UnidentifiedImageError, OSError, ValueError) as e:
        raise ImageError(f"could not decode image: {e}") from e
    longest = max(img.size)
    if longest > max_side:
        scale = max_side / longest
        img = img.resize((round(img.width * scale), round(img.height * scale)), Image.LANCZOS)
    out = io.BytesIO()
    img.save(out, "JPEG", quality=90)
    return out.getvalue()
