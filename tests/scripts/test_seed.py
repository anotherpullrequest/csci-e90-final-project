from types import SimpleNamespace

import boto3
import httpx

from scripts.seed import DEMO_USERS, CognitoSeeder, seed
from tests.catalog.test_tcgdex import SET_FIXTURE


class StubCognito:
    def __init__(self):
        self.users_created = set()
        self.groups = {}

    def ensure_user(self, email, group, password):
        self.users_created.add(email)
        self.groups[email] = group
        return "sub-" + email.split("@")[0]


def make_env(repos):
    http = httpx.Client(transport=httpx.MockTransport(lambda req: httpx.Response(200, json=SET_FIXTURE)))
    return SimpleNamespace(repos=repos, cognito=StubCognito(), http=http, password="Demo-password-123")


def test_seed_is_idempotent(repos):
    env = make_env(repos)
    seed(["sv03.5"], env)
    counts = seed(["sv03.5"], env)
    assert len(env.repos.catalog.all_cards()) == 2
    assert env.repos.prices.get("sv03.5-199").psa_cents[10] > 0
    assert env.cognito.users_created == {"ash@example.com", "misty@example.com", "admin@example.com"}
    assert env.cognito.groups["admin@example.com"] == "admin"
    misty = env.repos.inventory.list("sub-misty")
    assert misty and all(i.front_key is None for i in misty)
    assert env.repos.inventory.list("sub-ash") == []
    assert counts["cards"] == 2 and counts["users"] == 3


def test_cognito_seeder_creates_and_reuses_users(aws):
    client = boto3.client("cognito-idp", region_name="us-east-1")
    pool = client.create_user_pool(PoolName="p", UsernameAttributes=["email"])["UserPool"]["Id"]
    for g in ("collector", "admin"):
        client.create_group(UserPoolId=pool, GroupName=g)
    seeder = CognitoSeeder(client, pool)
    sub1 = seeder.ensure_user("ash@example.com", "collector", "Demo-password-123")
    sub2 = seeder.ensure_user("ash@example.com", "collector", "Demo-password-123")
    assert sub1 == sub2 and sub1
    groups = client.admin_list_groups_for_user(UserPoolId=pool, Username="ash@example.com")["Groups"]
    assert [g["GroupName"] for g in groups] == ["collector"]


def test_demo_users():
    assert DEMO_USERS == [("ash@example.com", "collector"), ("misty@example.com", "collector"),
                          ("admin@example.com", "admin")]
