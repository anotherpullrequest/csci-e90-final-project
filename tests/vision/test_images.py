import io

import pytest
from PIL import Image

from pokemanager.vision.images import ImageError, prepare_image
from tests.fakes import jpeg_bytes


def test_prepare_image_resizes_and_rotates():
    raw = jpeg_bytes(4000, 3000, exif_orientation=6)
    out = Image.open(io.BytesIO(prepare_image(raw)))
    assert out.size == (1176, 1568)
    assert out.format == "JPEG"


def test_prepare_image_never_enlarges_and_converts_png():
    out = Image.open(io.BytesIO(prepare_image(jpeg_bytes(600, 825, fmt="PNG"))))
    assert out.size == (600, 825) and out.format == "JPEG"


def test_prepare_image_rejects_garbage():
    with pytest.raises(ImageError):
        prepare_image(b"not an image")
