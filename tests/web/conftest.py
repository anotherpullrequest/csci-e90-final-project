import base64
import json

import boto3
import pytest
from fastapi.testclient import TestClient

from pokemanager.models import CardPrices, CatalogCard, IdentifyResult, InventoryItem, User
from pokemanager.pipeline.steps import Deps
from pokemanager.web.app import create_app
from pokemanager.web.auth import current_user, optional_user
from tests.fakes import estimate, test_settings


@pytest.fixture
def deps(repos):
    s3 = boto3.client("s3", region_name="us-east-1")
    s3.create_bucket(Bucket="photos")
    repos.catalog.put_many([
        CatalogCard("sv03.5-199", "Charizard ex", "sv03.5", "151", "199", 165, "https://img/199/high.png"),
        CatalogCard("sv03.5-006", "Charizard ex", "sv03.5", "151", "6", 165, "https://img/006/high.png"),
        CatalogCard("sv03.5-025", "Pikachu", "sv03.5", "151", "25", 165, None),
    ])
    repos.prices.put(CardPrices("sv03.5-199", 10000, {9: 30000, 8: 15000}))
    repos.prices.put(CardPrices("sv03.5-006", 2500, {9: 5000, 8: 3000}))
    return Deps(settings=test_settings(), s3=s3, bedrock=None, kb=None, repos=repos)


@pytest.fixture
def app(deps):
    return create_app(deps.settings, deps)


@pytest.fixture
def client_no_auth(app):
    return TestClient(app)


@pytest.fixture
def client(app):
    ash = User("ash", "ash@example.com", "collector")
    app.dependency_overrides[current_user] = lambda: ash
    app.dependency_overrides[optional_user] = lambda: ash
    return TestClient(app)


@pytest.fixture
def seeded(deps):
    for i, card in enumerate(["sv03.5-199", "sv03.5-006"]):
        deps.repos.inventory.add(InventoryItem("ash", f"i{i}", card, None, None, f"2026-11-0{i + 1}T00:00:00Z"))


@pytest.fixture
def misty_upload(deps):
    deps.repos.uploads.create("misty", "mu1")
    return "mu1"


@pytest.fixture
def ready_upload(deps):
    r = deps.repos
    r.uploads.create("ash", "u1")
    r.uploads.save_identify("ash", "u1", IdentifyResult("Charizard ex", "151", "199/165", "full art", 0.9),
                            "sv03.5-199", ["sv03.5-006"])
    r.uploads.set_status("ash", "u1", "ready")
    from pokemanager.grading.math import worth_it
    est = estimate({9: 0.5, 8: 0.5})
    r.grading.put("ash", "u1", est, worth_it(est, r.prices.get("sv03.5-199"), 2500, 1000))
    return "u1"


def decode_policy(post):
    return json.loads(base64.b64decode(post["fields"]["policy"]))


@pytest.fixture
def graded_item(deps, ready_upload):
    deps.repos.inventory.add(InventoryItem("ash", ready_upload, "sv03.5-199", "photos/ash/u1/front.jpg",
                                           "photos/ash/u1/back.jpg", "2026-11-27T00:00:00Z"))
    return ready_upload


@pytest.fixture
def graded_item_no_prices(deps):
    deps.repos.inventory.add(InventoryItem("ash", "np1", "sv03.5-025", None, None, "2026-11-27T00:00:00Z"))
    deps.repos.grading.put("ash", "np1", estimate({9: 0.5, 8: 0.5}), None)
    return "np1"


@pytest.fixture
def misty_item(deps):
    deps.repos.inventory.add(InventoryItem("misty", "m1", "sv03.5-199", None, None, "2026-11-27T00:00:00Z"))
    return "m1"
