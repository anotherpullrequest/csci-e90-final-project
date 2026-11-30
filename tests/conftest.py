import os
from types import SimpleNamespace

import boto3
import pytest
from moto import mock_aws

os.environ.setdefault("AWS_DEFAULT_REGION", "us-east-1")


@pytest.fixture
def aws():
    for k in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN"):
        os.environ[k] = "testing"
    with mock_aws():
        yield


@pytest.fixture
def ddb(aws):
    from pokemanager.repos.tables import TABLE_SPECS, create_tables
    resource = boto3.resource("dynamodb", region_name="us-east-1")
    create_tables(resource, {name: name for name in TABLE_SPECS})
    return resource


@pytest.fixture
def repos(ddb):
    from pokemanager.repos.tables import build_repos
    return build_repos(ddb, {name: name for name in ("catalog", "prices", "uploads", "inventory", "grading", "sessions", "price_history")})


@pytest.fixture
def ns():
    return SimpleNamespace
