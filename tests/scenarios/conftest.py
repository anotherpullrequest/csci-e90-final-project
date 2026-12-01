"""Live scenario runner fixtures: real Cognito tokens, the deployed Gateway and the real tables.

Run before every recording:  set -a; source .env; set +a; PM_LIVE=1 .venv/bin/python -m pytest tests/scenarios -q
The demo password is read from .demo-password and never printed.
"""
import os
import time
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[2]
REGION = "us-east-1"


def pytest_collection_modifyitems(config, items):
    if os.environ.get("PM_LIVE") == "1":
        return
    skip = pytest.mark.skip(reason="live AWS scenario run: set PM_LIVE=1")
    for item in items:
        if "scenarios" in str(item.fspath):
            item.add_marker(skip)


@pytest.fixture(scope="session")
def live():
    import boto3

    from pokemanager.repos.tables import build_repos
    from scripts.seed import TABLES, output_key, stack_outputs

    cfn = boto3.client("cloudformation", region_name=REGION)
    data, ident = stack_outputs(cfn, "PokeManagerData"), stack_outputs(cfn, "PokeManagerIdentity")
    pool = ident["UserPoolId"]
    idp = boto3.client("cognito-idp", region_name=REGION)
    client_id = next(c["ClientId"] for c in idp.list_user_pool_clients(UserPoolId=pool, MaxResults=10)["UserPoolClients"])
    ssm = boto3.client("ssm", region_name=REGION)
    gateway_url = ssm.get_parameter(Name="/pokemanager/gateway_url")["Parameter"]["Value"]
    password = (ROOT / ".demo-password").read_text().strip()

    def sign_in(email):
        r = idp.admin_initiate_auth(UserPoolId=pool, ClientId=client_id, AuthFlow="ADMIN_USER_PASSWORD_AUTH",
                                    AuthParameters={"USERNAME": email, "PASSWORD": password})
        token = r["AuthenticationResult"]["AccessToken"]
        sub = next(a["Value"] for a in idp.admin_get_user(UserPoolId=pool, Username=email)["UserAttributes"]
                   if a["Name"] == "sub")
        return SimpleNamespace(token=token, sub=sub)

    repos = build_repos(boto3.resource("dynamodb", region_name=REGION), {k: data[output_key(k)] for k in TABLES})
    frank, bob = sign_in("frank@example.com"), sign_in("bob@example.com")
    return SimpleNamespace(repos=repos, gateway_url=gateway_url, frank=frank, bob=bob,
                           users={"frank": frank.sub, "bob": bob.sub})


@pytest.fixture
def reset(live):
    from scripts.seed_demo import seed_demo

    def run():
        now = datetime.now(UTC)
        seed_demo(live.repos, live.users, now.date(), int(now.timestamp()))
    run()
    return run


@pytest.fixture
def call(live):
    import asyncio

    import httpx

    from pokemanager.web.gateway_client import GatewayClient

    def do(who, tool, args, session="pm-scenario-" + str(int(time.time())), source="agent"):
        async def go():
            async with httpx.AsyncClient() as http:
                return await GatewayClient(live.gateway_url, http).call_tool(
                    getattr(live, who).token, session, tool, args, source)
        return asyncio.run(go())
    return do
