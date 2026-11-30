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
    assert env.cognito.users_created == {"frank@example.com", "bob@example.com", "admin@example.com"}
    assert env.cognito.groups["admin@example.com"] == "admin"
    bob = env.repos.inventory.list("sub-bob")
    assert bob and all(i.front_key is None for i in bob)
    assert env.repos.inventory.list("sub-frank") == []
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
    assert DEMO_USERS == [("frank@example.com", "collector"), ("bob@example.com", "collector"),
                          ("admin@example.com", "admin")]


# --- Plan 1b: price history and Frank's 100 cards ---------------------------------------------------------------
from datetime import date  # noqa: E402

BIG_SET = {"id": "sv03.5", "name": "151", "cardCount": {"official": 165, "total": 120},
           "cards": [{"id": f"sv03.5-{i:03d}", "localId": f"{i:03d}", "name": f"Card {i}"} for i in range(1, 121)]}


def big_env(repos, state):
    """Cards 111-120 have no price. Price (dollars) = card number * multiplier."""
    def h(req):
        path = req.url.path
        if path.endswith("/sets/sv03.5"):
            return httpx.Response(200, json=BIG_SET)
        n = int(path.rsplit("-", 1)[-1])
        if n > 110:
            return httpx.Response(200, json={})
        return httpx.Response(200, json={"pricing": {"tcgplayer": {"normal": {"marketPrice": n * state["mult"]}}}})
    return SimpleNamespace(repos=repos, cognito=StubCognito(), http=httpx.Client(transport=httpx.MockTransport(h)),
                           password="Demo-password-123")


def frank(repos):
    return sorted((i.item_id, i.card_id, i.added_at) for i in repos.inventory.list("sub-frank"))


def test_frank_gets_100_items_with_top_10(repos):
    counts = seed(["sv03.5"], big_env(repos, {"mult": 1.0}), today=date(2026, 11, 30), history_days=30)
    items = repos.inventory.list("sub-frank")
    assert len(items) == 100 and counts["frank_items"] == 100
    assert all(i.item_id.startswith("seed-frank-") and i.front_key is None for i in items)
    assert {f"sv03.5-{n:03d}" for n in range(101, 111)} <= {i.card_id for i in items}
    assert all("2025-01-04" <= i.added_at[:10] <= "2026-11-30" for i in items)
    assert len({i.card_id for i in items}) == 100


def test_rerun_later_day_keeps_frank_items(repos):
    state = {"mult": 1.0}
    seed(["sv03.5"], big_env(repos, state), today=date(2026, 11, 30), history_days=30)
    before = frank(repos)
    state["mult"] = 3.0
    counts = seed(["sv03.5"], big_env(repos, state), today=date(2026, 12, 3), history_days=30)
    assert frank(repos) == before and counts["frank_items"] == 0


def test_history_seeded_and_rerun_keeps_real_and_sample(repos):
    state = {"mult": 1.0}
    seed(["sv03.5"], big_env(repos, state), today=date(2026, 11, 30), history_days=30)
    h = repos.price_history.get("sv03.5-001")
    sample = {d: c for d, c in h.points.items() if d <= "2026-11-29"}
    assert h.sample_until == "2026-11-29" and len(sample) == 30 and min(sample) == "2026-10-31"
    assert h.points["2026-11-30"] == 100 and sample["2026-11-29"] == 100
    state["mult"] = 2.0
    seed(["sv03.5"], big_env(repos, state), today=date(2026, 12, 1), history_days=30)
    h2 = repos.price_history.get("sv03.5-001")
    assert h2.sample_until == "2026-11-29"
    assert {d: c for d, c in h2.points.items() if d <= "2026-11-29"} == sample
    assert h2.points["2026-11-30"] == 100 and h2.points["2026-12-01"] == 200


def test_unpriced_cards_have_no_history(repos):
    seed(["sv03.5"], big_env(repos, {"mult": 1.0}), today=date(2026, 11, 30), history_days=30)
    assert repos.price_history.get("sv03.5-111") is None


def test_seed_sets_real_raw_price(repos):
    seed(["sv03.5"], big_env(repos, {"mult": 1.0}), today=date(2026, 11, 30), history_days=30)
    assert repos.prices.get("sv03.5-001").raw_cents == 100


def test_output_keys_match_data_stack():
    import aws_cdk as cdk
    from aws_cdk.assertions import Template

    from infra.app import build
    from scripts.seed import TABLES, output_key
    stacks = build(cdk.App(context={"budget_email": "you@example.com", "account": "123456789012"}))
    outputs = Template.from_stack(stacks.data).to_json()["Outputs"]
    assert all(output_key(t) in outputs for t in TABLES)
