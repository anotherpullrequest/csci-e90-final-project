"""Seed the catalog, prices, demo users, collections and price history. Safe to re-run.

    DEMO_PASSWORD=... python scripts/seed.py --sets sv03.5 --env-from-stack
"""
import argparse
import json
import os
import random
import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from pokemanager.catalog.tcgdex import fetch_set  # noqa: E402
from pokemanager.models import CardPrices, InventoryItem  # noqa: E402
from pokemanager.prices.refresh import RefreshError, refresh_prices  # noqa: E402
from pokemanager.prices.sample import sample_walk  # noqa: E402

SEED_DIR = ROOT / "data" / "seed"
TABLES = ("catalog", "prices", "uploads", "inventory", "grading", "sessions", "price_history")
FRANK = "frank@example.com"
FRANK_COUNT, FRANK_TOP, FRANK_SPREAD_DAYS = 100, 10, 700
DEMO_USERS = [("frank@example.com", "collector"), ("bob@example.com", "collector"), ("admin@example.com", "admin")]


class CognitoSeeder:
    def __init__(self, client, user_pool_id: str):
        self.client, self.pool = client, user_pool_id

    def ensure_user(self, email: str, group: str, password: str) -> str:
        try:
            self.client.admin_create_user(
                UserPoolId=self.pool, Username=email, MessageAction="SUPPRESS",
                UserAttributes=[{"Name": "email", "Value": email}, {"Name": "email_verified", "Value": "true"}])
        except self.client.exceptions.UsernameExistsException:
            pass
        self.client.admin_set_user_password(UserPoolId=self.pool, Username=email, Password=password, Permanent=True)
        self.client.admin_add_user_to_group(UserPoolId=self.pool, Username=email, GroupName=group)
        attrs = self.client.admin_get_user(UserPoolId=self.pool, Username=email)["UserAttributes"]
        return next(a["Value"] for a in attrs if a["Name"] == "sub")


def load_prices(path: Path = SEED_DIR / "prices.json") -> list[CardPrices]:
    data = json.loads(path.read_text())
    return [CardPrices(card_id, int(v["raw_cents"]), {int(g): int(c) for g, c in v["psa_cents"].items()})
            for card_id, v in data.items() if not card_id.startswith("_")]


def seed_history(repos, today: date, days: int) -> int:
    """Give every card with a real price `days` of sample history ending the day before its first real point.

    A card that already has sample_until keeps it, and the walk is anchored on its earliest real point, so a re-run
    on a later day regenerates the same sample and never touches real points."""
    ids = [c.card_id for c in repos.catalog.all_cards()]
    done = 0
    for card_id, h in repos.price_history.get_many(ids).items():
        real = {d: c for d, c in h.points.items() if h.sample_until is None or d > h.sample_until}
        if not real:
            continue
        anchor_day = min(real)
        last_day = date.fromisoformat(h.sample_until) if h.sample_until else (
            date.fromisoformat(anchor_day) - timedelta(days=1))
        repos.price_history.put_sample(card_id, sample_walk(card_id, real[anchor_day], last_day, days),
                                       last_day.isoformat())
        done += 1
    return done


def seed_frank(repos, frank_sub: str, today: date) -> int:
    """Frank's 100 cards: the 10 most valuable priced cards plus 90 random ones, bought over the last 700 days.

    Only the first run picks; if any seed-frank-* item exists, nothing changes (delete them to re-pick)."""
    if any(i.item_id.startswith("seed-frank-") for i in repos.inventory.list(frank_sub)):
        return 0
    day = today.isoformat()
    histories = repos.price_history.get_many([c.card_id for c in repos.catalog.all_cards()])
    priced = sorted(((h.points[day], cid) for cid, h in histories.items() if day in h.points),
                    key=lambda p: (-p[0], p[1]))
    top = [cid for _, cid in priced[:FRANK_TOP]]
    rest = sorted(cid for _, cid in priced[FRANK_TOP:])
    rng = random.Random("frank")
    picks = top + rng.sample(rest, min(FRANK_COUNT - len(top), len(rest)))
    dated = sorted(((today - timedelta(days=rng.randrange(FRANK_SPREAD_DAYS))).isoformat(), cid) for cid in picks)
    for n, (added, card_id) in enumerate(dated, start=1):
        repos.inventory.add(InventoryItem(frank_sub, f"seed-frank-{n:03d}", card_id, None, None, f"{added}T12:00:00Z"))
    return len(dated)


def seed(sets: list[str], env, today: date | None = None, history_days: int = 730) -> dict:
    today = today or datetime.now(UTC).date()
    cards = 0
    for set_id in sets:
        batch = fetch_set(set_id, env.http)
        env.repos.catalog.put_many(batch)
        cards += len(batch)
    prices = load_prices()
    for p in prices:
        env.repos.prices.put(p)
    subs = {email: env.cognito.ensure_user(email, group, env.password) for email, group in DEMO_USERS}
    collections = json.loads((SEED_DIR / "collections.json").read_text())
    items = 0
    for email, rows in collections.items():
        for row in rows:
            env.repos.inventory.add(InventoryItem(subs[email], row["item_id"], row["card_id"], None, None, row["added_at"]))
            items += 1
    try:  # today's real prices first: they anchor the sample history
        priced = refresh_prices(env.repos, env.http, today.isoformat())["priced"]
    except RefreshError:
        priced = 0
    history = seed_history(env.repos, today, history_days)
    frank_items = seed_frank(env.repos, subs[FRANK], today)
    return {"cards": cards, "prices": len(prices), "users": len(subs), "items": items, "priced": priced,
            "history": history, "frank_items": frank_items}


def output_key(table: str) -> str:
    """CloudFormation output key for a table: CDK drops the underscore ("price_history" -> "TablePriceHistory")."""
    return "Table" + table.title().replace("_", "")


def stack_outputs(cfn, stack: str) -> dict:
    outs = cfn.describe_stacks(StackName=stack)["Stacks"][0].get("Outputs", [])
    return {o["OutputKey"]: o["OutputValue"] for o in outs}


def main(argv=None) -> int:
    import boto3
    import httpx

    from pokemanager.repos.tables import build_repos

    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--sets", action="append", required=True, help="TCGdex set id, e.g. sv03.5 (repeatable)")
    ap.add_argument("--env-from-stack", action="store_true", help="read table names and pool id from CloudFormation")
    ap.add_argument("--region", default="us-east-1")
    ap.add_argument("--history-days", type=int, default=730, help="days of sample price history (default 730)")
    args = ap.parse_args(argv)
    password = os.environ.get("DEMO_PASSWORD")
    if not password:
        print("Set DEMO_PASSWORD (min 12 chars, upper, lower, digit, symbol).", file=sys.stderr)
        return 2
    if args.env_from_stack:
        cfn = boto3.client("cloudformation", region_name=args.region)
        data, ident = stack_outputs(cfn, "PokeManagerData"), stack_outputs(cfn, "PokeManagerIdentity")
        names = {k: data[output_key(k)] for k in TABLES}
        pool_id = ident["UserPoolId"]
    else:
        names = {k: os.environ[f"TABLE_{k.upper()}"] for k in TABLES}
        pool_id = os.environ["COGNITO_USER_POOL_ID"]
    env = SimpleNamespace(
        repos=build_repos(boto3.resource("dynamodb", region_name=args.region), names),
        cognito=CognitoSeeder(boto3.client("cognito-idp", region_name=args.region), pool_id),
        http=httpx.Client(), password=password)
    counts = seed(args.sets, env, history_days=args.history_days)
    print(f"seeded: {counts['cards']} cards, {counts['prices']} placeholder prices, {counts['users']} users, "
          f"{counts['items']} items; {counts['priced']} real prices today, {counts['history']} sample histories, "
          f"{counts['frank_items']} new Frank items")
    return 0


if __name__ == "__main__":
    sys.exit(main())
