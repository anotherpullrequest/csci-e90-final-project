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


def test_frank_pick_caps_at_priced_cards(repos):
    counts = seed(["sv03.5"], big_env(repos, {"mult": 1.0}), today=date(2026, 11, 30), history_days=30)
    items = repos.inventory.list("sub-frank")
    assert len(items) == 110 and counts["frank_items"] == 110
    assert all(i.item_id.startswith("seed-frank-") and i.front_key is None for i in items)
    assert all("2024-12-30" <= i.added_at[:10] <= "2026-11-30" for i in items)
    assert len({i.card_id for i in items}) == 110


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


# --- Plan 1c: whole series, release-aware history, Frank's 500 -------------------------------------------------
def set_json(set_id, name, n, serie, release):
    return {"id": set_id, "name": name, "cardCount": {"official": n, "total": n}, "releaseDate": release,
            "serie": {"id": serie[0], "name": serie[1]},
            "cards": [{"id": f"{set_id}-{i:03d}", "localId": f"{i:03d}", "name": f"{name} {i}"} for i in range(1, n + 1)]}


def series_env(repos, state, sizes=(300, 300, 80)):
    """sv = [sv03.5, sv02]; 30th separate. Price = number * mult (sv) or number * mult / 2 (30th)."""
    sv, me = ("sv", "Scarlet & Violet"), ("me", "Mega Evolution")
    sets = {"sv03.5": set_json("sv03.5", "151", sizes[0], sv, "2023-09-22"),
            "sv02": set_json("sv02", "Paldea Evolved", sizes[1], sv, "2023-06-09"),
            "30th": set_json("30th", "30th Celebration", sizes[2], me, "2026-09-16"),
            "me06": set_json("me06", "Delta Reign", sizes[3] if len(sizes) > 3 else 5, me, "2026-11-06")}

    def h(req):
        path = req.url.path
        if path.endswith("/series/sv"):
            return httpx.Response(200, json={"sets": [{"id": "sv03.5"}, {"id": "sv02"}]})
        if "/sets/" in path:
            return httpx.Response(200, json=sets[path.rsplit("/", 1)[-1]])
        cid = path.rsplit("/", 1)[-1]
        n = int(cid.rsplit("-", 1)[-1])
        price = n * state["mult"] / (2 if cid.startswith(("30th", "me06")) else 1)
        return httpx.Response(200, json={"pricing": {"tcgplayer": {"normal": {"marketPrice": price}}}})
    return SimpleNamespace(repos=repos, cognito=StubCognito(), http=httpx.Client(transport=httpx.MockTransport(h)),
                           password="Demo-password-123")


TODAY = date(2026, 11, 30)


def test_series_flag_loads_every_set_in_series(repos):
    env = series_env(repos, {"mult": 1.0}, sizes=(3, 4, 2))
    counts = seed(["sv03.5", "30th"], env, today=TODAY, history_days=5, series=["sv"])
    assert {c.set_id for c in repos.catalog.all_cards()} == {"sv03.5", "sv02", "30th"}
    assert counts["cards"] == 9
    assert repos.catalog.get("sv02-001").series_name == "Scarlet & Violet"


def test_frank_gets_500_with_top_25_and_50_from_30th(repos):
    counts = seed(["30th"], series_env(repos, {"mult": 1.0}), today=TODAY, history_days=3, series=["sv"])
    items = repos.inventory.list("sub-frank")
    ids = {i.card_id for i in items}
    assert len(items) == 500 == counts["frank_items"] and len(ids) == 500
    top25 = {f"sv02-{n:03d}" for n in range(288, 301)} | {f"sv03.5-{n:03d}" for n in range(289, 301)}
    assert top25 <= ids
    thirty = {c for c in ids if c.startswith("30th-")}
    assert len(thirty) == 50 and {f"30th-{n:03d}" for n in range(71, 81)} <= thirty


def test_frank_added_dates_not_before_set_release(repos):
    seed(["30th"], series_env(repos, {"mult": 1.0}), today=TODAY, history_days=3, series=["sv"])
    items = repos.inventory.list("sub-frank")
    assert all(i.added_at[:10] >= "2026-09-16" for i in items if i.card_id.startswith("30th-"))
    assert all("2024-12-30" <= i.added_at[:10] <= "2026-11-30" for i in items)
    assert len({i.added_at[:10] for i in items}) > 100


def test_sample_history_starts_at_release(repos):
    seed(["30th"], series_env(repos, {"mult": 1.0}, sizes=(1, 1, 1)), today=TODAY, history_days=730, series=["sv"])
    h30 = repos.price_history.get("30th-001")
    assert min(h30.points) == "2026-09-16" and h30.sample_until == "2026-11-29" and len(h30.points) == 76
    hsv = repos.price_history.get("sv02-001")
    assert len(hsv.points) == 731


def test_repick_frank_replaces_seeded_items(repos):
    state = {"mult": 1.0}
    seed(["30th"], series_env(repos, state), today=TODAY, history_days=2, series=["sv"])
    before = frank(repos)
    state["mult"] = 3.0
    counts = seed(["30th"], series_env(repos, state), today=date(2026, 12, 2), history_days=2, series=["sv"],
                  repick_frank=True)
    assert counts["frank_removed"] == 500 and counts["frank_items"] == 500
    assert len(repos.inventory.list("sub-frank")) == 500 and frank(repos) != before


def test_repick_keeps_live_uploads(repos):
    from pokemanager.models import InventoryItem
    env = series_env(repos, {"mult": 1.0}, sizes=(10, 10, 5))
    seed(["30th"], env, today=TODAY, history_days=2, series=["sv"])
    repos.inventory.add(InventoryItem("sub-frank", "upl-1", "sv02-001", "photos/x/front.jpg", None,
                                      "2026-11-29T10:00:00Z"))
    seed(["30th"], env, today=TODAY, history_days=2, series=["sv"], repick_frank=True)
    assert repos.inventory.get("sub-frank", "upl-1") is not None


def test_frank_pick_waits_when_most_prices_failed(repos):
    """If TCGdex priced under half the catalog today, don't lock Frank into a thin pick."""
    env = series_env(repos, {"mult": 1.0}, sizes=(10, 10, 10))
    real = env.http._transport.handler

    def flaky(req):
        if "/cards/" in req.url.path and not req.url.path.endswith(("-001", "-002")):
            return httpx.Response(503)
        return real(req)
    env.http = httpx.Client(transport=httpx.MockTransport(flaky))
    counts = seed(["30th"], env, today=TODAY, history_days=2, series=["sv"])
    assert counts["frank_items"] == 0 and repos.inventory.list("sub-frank") == []
    counts = seed(["30th"], series_env(repos, {"mult": 1.0}, sizes=(10, 10, 10)), today=TODAY, history_days=2,
                  series=["sv"])
    assert counts["frank_items"] == 30


def test_frank_mega_evolution_mix_50_30th_and_30_delta_reign(repos):
    seed(["30th", "me06"], series_env(repos, {"mult": 1.0}, sizes=(300, 300, 80, 60)), today=TODAY, history_days=2,
         series=["sv"])
    ids = {i.card_id for i in repos.inventory.list("sub-frank")}
    assert len(ids) == 500
    assert sum(c.startswith("30th-") for c in ids) == 50
    delta = {c for c in ids if c.startswith("me06-")}
    assert len(delta) == 30 and {f"me06-{n:03d}" for n in range(51, 61)} <= delta


def test_featured_sets_config_spreads_beyond_151():
    from scripts.seed import FRANK_COUNT, FRANK_FEATURED, FRANK_TOP
    assert FRANK_FEATURED["sv08.5"][0] == 40  # Prismatic Evolutions
    assert {"sv08", "sv04.5", "sv10", "30th", "me06"} <= set(FRANK_FEATURED)
    assert "sv03.5" not in FRANK_FEATURED
    assert FRANK_TOP + sum(n for n, _ in FRANK_FEATURED.values()) < FRANK_COUNT


def test_any_featured_set_gets_its_count(repos, monkeypatch):
    import scripts.seed as seed_mod
    monkeypatch.setattr(seed_mod, "FRANK_FEATURED", {"sv02": (40, 10), "30th": (20, 5)})
    seed(["30th"], series_env(repos, {"mult": 1.0}), today=TODAY, history_days=2, series=["sv"])
    ids = {i.card_id for i in repos.inventory.list("sub-frank")}
    assert sum(c.startswith("sv02-") for c in ids) == 40 and sum(c.startswith("30th-") for c in ids) == 20
