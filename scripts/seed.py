"""Seed the catalog, prices, demo users and collections. Safe to re-run.

    DEMO_PASSWORD=... python scripts/seed.py --sets sv03.5 --env-from-stack
"""
import argparse
import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from pokemanager.catalog.tcgdex import fetch_set  # noqa: E402
from pokemanager.models import CardPrices, InventoryItem  # noqa: E402

SEED_DIR = ROOT / "data" / "seed"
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


def seed(sets: list[str], env) -> dict:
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
    return {"cards": cards, "prices": len(prices), "users": len(subs), "items": items}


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
    args = ap.parse_args(argv)
    password = os.environ.get("DEMO_PASSWORD")
    if not password:
        print("Set DEMO_PASSWORD (min 12 chars, upper, lower, digit, symbol).", file=sys.stderr)
        return 2
    if args.env_from_stack:
        cfn = boto3.client("cloudformation", region_name=args.region)
        data, ident = stack_outputs(cfn, "PokeManagerData"), stack_outputs(cfn, "PokeManagerIdentity")
        names = {k: data[f"Table{k.title()}"] for k in ("catalog", "prices", "uploads", "inventory", "grading", "sessions")}
        pool_id = ident["UserPoolId"]
    else:
        names = {k: os.environ[f"TABLE_{k.upper()}"] for k in ("catalog", "prices", "uploads", "inventory", "grading", "sessions")}
        pool_id = os.environ["COGNITO_USER_POOL_ID"]
    env = SimpleNamespace(
        repos=build_repos(boto3.resource("dynamodb", region_name=args.region), names),
        cognito=CognitoSeeder(boto3.client("cognito-idp", region_name=args.region), pool_id),
        http=httpx.Client(), password=password)
    counts = seed(args.sets, env)
    print(f"seeded: {counts['cards']} cards, {counts['prices']} prices, {counts['users']} users, {counts['items']} items")
    return 0


if __name__ == "__main__":
    sys.exit(main())
