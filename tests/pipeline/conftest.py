import boto3
import pytest

from pokemanager.models import CardPrices, CatalogCard
from pokemanager.pipeline.steps import Deps
from tests.fakes import CHARIZARD, FakeBedrock, grade_reply, jpeg_bytes, test_settings


def _deps(repos, record_card):
    s3 = boto3.client("s3", region_name="us-east-1")
    s3.create_bucket(Bucket="photos")
    for name in ("front.jpg", "back.jpg"):
        s3.put_object(Bucket="photos", Key=f"photos/ash/u1/{name}", Body=jpeg_bytes())
    repos.catalog.put_many([
        CatalogCard("sv03.5-199", "Charizard ex", "sv03.5", "151", "199", 165, None),
        CatalogCard("sv04-199", "Other Card", "sv04", "Paradox Rift", "199", 182, None),
    ])
    repos.prices.put(CardPrices("sv03.5-199", 10000, {9: 30000, 8: 15000}))
    repos.uploads.create("ash", "u1")
    bedrock = FakeBedrock({"record_card": record_card, "record_grade": grade_reply({"9": 1, "8": 1})})
    return Deps(settings=test_settings(), s3=s3, bedrock=bedrock, kb=None, repos=repos)


@pytest.fixture
def deps(repos):
    return _deps(repos, CHARIZARD)


@pytest.fixture
def deps_unknown_card(repos):
    return _deps(repos, {"name": "Not A Card", "set_name": "?", "collector_number": "999/999", "variant": "",
                         "confidence": 0.2})
