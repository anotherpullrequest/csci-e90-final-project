"""Seed the catalog, prices, demo users, collections and price history. Safe to re-run.

    DEMO_PASSWORD=... python scripts/seed.py --sets sv03.5 --env-from-stack
    DEMO_PASSWORD=... python scripts/seed.py --demo --env-from-stack     # reset the assistant demo state only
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
sys.path.insert(0, str(ROOT))

from pokemanager.catalog.tcgdex import fetch_series_set_ids, fetch_set  # noqa: E402
from pokemanager.models import CardPrices, InventoryItem  # noqa: E402
from pokemanager.prices.refresh import RefreshError, refresh_prices  # noqa: E402
from pokemanager.prices.sample import sample_walk  # noqa: E402

SEED_DIR = ROOT / "data" / "seed"
TABLES = ("catalog", "prices", "uploads", "inventory", "grading", "sessions", "price_history", "listings", "wallets",
          "market_orders", "grading_orders", "shop_orders", "returns", "pending_confirmations", "decisions", "frontpage")
FRANK = "frank@example.com"
FRANK_COUNT, FRANK_TOP, FRANK_SPREAD_DAYS = 500, 25, 700
# Sets the author asked to see in Frank's collection: set id -> (how many, how many are its most valuable).
# The rest of the 500 is random across every priced card, so 151 and the other sets still appear.
FRANK_FEATURED = {
    "sv08.5": (40, 10),  # Prismatic Evolutions
    "sv08": (25, 5),     # Surging Sparks
    "sv04.5": (25, 5),   # Paldean Fates
    "sv10": (25, 5),     # Destined Rivals
    "30th": (50, 10),    # 30th Celebration (Mega Evolution)
    "me06": (30, 10),    # Delta Reign (Mega Evolution)
}
FRANK_MIN_PRICED_SHARE = 0.5  # don't pick from a partial price run (TCGdex 503s); the next seed run picks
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
    """Give every card with a real price sample history ending the day before its first real point.

    The history starts no earlier than the card's set release date (at most `days` long). A card that already has
    sample_until keeps it, and the walk is anchored on its earliest real point, so a re-run on a later day regenerates
    the same sample and never touches real points."""
    cards = {c.card_id: c for c in repos.catalog.all_cards()}
    done = 0
    for card_id, h in repos.price_history.get_many(list(cards)).items():
        real = {d: c for d, c in h.points.items() if h.sample_until is None or d > h.sample_until}
        if not real:
            continue
        anchor_day = min(real)
        last_day = date.fromisoformat(h.sample_until) if h.sample_until else (
            date.fromisoformat(anchor_day) - timedelta(days=1))
        n = days
        release = cards[card_id].release_date if card_id in cards else None
        if release:
            n = max(1, min(days, (date.fromisoformat(anchor_day) - date.fromisoformat(release)).days))
        repos.price_history.put_sample(card_id, sample_walk(card_id, real[anchor_day], last_day, n),
                                       last_day.isoformat())
        done += 1
    return done


def remove_frank_seeded(repos, frank_sub: str) -> int:
    """Delete Frank's seed-frank-* items (never his own uploads). Returns how many were removed."""
    seeded = [i for i in repos.inventory.list(frank_sub) if i.item_id.startswith("seed-frank-")]
    for i in seeded:
        repos.inventory.delete(frank_sub, i.item_id)
    return len(seeded)


def seed_frank(repos, frank_sub: str, today: date) -> int:
    """Frank's 500 cards: the 25 most valuable priced cards; a set number from each FRANK_FEATURED set (Prismatic
    Evolutions, Surging Sparks, Paldean Fates, Destined Rivals, 30th Celebration, Delta Reign), each led by its most
    valuable; and the rest at random across all priced cards. Purchase dates fall in the last 700 days but never before the set's release.

    Only the first run picks; if any seed-frank-* item exists, nothing changes (use --repick-frank)."""
    if any(i.item_id.startswith("seed-frank-") for i in repos.inventory.list(frank_sub)):
        return 0
    day = today.isoformat()
    cards = {c.card_id: c for c in repos.catalog.all_cards()}
    histories = repos.price_history.get_many(list(cards))
    priced = sorted(((h.points[day], cid) for cid, h in histories.items() if day in h.points),
                    key=lambda p: (-p[0], p[1]))
    if len(priced) < FRANK_MIN_PRICED_SHARE * len(cards):
        return 0
    rng = random.Random("frank")
    picks = [cid for _, cid in priced[:FRANK_TOP]]
    chosen = set(picks)
    for set_id, (count, top_n) in FRANK_FEATURED.items():
        featured = [cid for _, cid in priced if cards[cid].set_id == set_id]
        need = count - sum(1 for cid in picks if cards[cid].set_id == set_id)
        top_featured = [cid for cid in featured if cid not in chosen][:min(top_n, max(need, 0))]
        rest_featured = sorted(cid for cid in featured if cid not in chosen and cid not in top_featured)
        more = rng.sample(rest_featured, min(max(need - len(top_featured), 0), len(rest_featured)))
        picks += top_featured + more
        chosen.update(top_featured + more)
    others = sorted(cid for _, cid in priced if cid not in chosen and cards[cid].set_id not in FRANK_FEATURED)
    picks += rng.sample(others, min(FRANK_COUNT - len(picks), len(others)))
    earliest = today - timedelta(days=FRANK_SPREAD_DAYS)
    dated = []
    for cid in picks:
        release = cards[cid].release_date
        lo = max(earliest, date.fromisoformat(release)) if release else earliest
        lo = min(lo, today)
        dated.append(((lo + timedelta(days=rng.randrange((today - lo).days + 1))).isoformat(), cid))
    dated.sort()
    for n, (added, card_id) in enumerate(dated, start=1):
        repos.inventory.add(InventoryItem(frank_sub, f"seed-frank-{n:03d}", card_id, None, None, f"{added}T12:00:00Z"))
    return len(dated)


def seed(sets: list[str], env, today: date | None = None, history_days: int = 730, series: list[str] | None = None,
         repick_frank: bool = False) -> dict:
    today = today or datetime.now(UTC).date()
    set_ids: list[str] = []
    for series_id in series or []:
        set_ids += fetch_series_set_ids(series_id, env.http)
    set_ids = list(dict.fromkeys(set_ids + list(sets)))
    cards = 0
    for set_id in set_ids:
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
    removed = remove_frank_seeded(env.repos, subs[FRANK]) if repick_frank else 0
    frank_items = seed_frank(env.repos, subs[FRANK], today)
    return {"cards": cards, "prices": len(prices), "users": len(subs), "items": items, "priced": priced,
            "history": history, "frank_removed": removed, "frank_items": frank_items}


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
    ap.add_argument("--sets", action="append", default=[], help="TCGdex set id, e.g. sv03.5 (repeatable)")
    ap.add_argument("--series", action="append", default=[], help="TCGdex series id: load all its sets, e.g. sv")
    ap.add_argument("--repick-frank", action="store_true", help="replace Frank's seed-frank-* cards with a new pick")
    ap.add_argument("--env-from-stack", action="store_true", help="read table names and pool id from CloudFormation")
    ap.add_argument("--region", default="us-east-1")
    ap.add_argument("--demo", action="store_true", help="(re)seed the assistant demo state; runs after any catalog seed")
    ap.add_argument("--history-days", type=int, default=730, help="days of sample price history (default 730)")
    args = ap.parse_args(argv)
    if not args.sets and not args.series and not args.demo:
        ap.error("give at least one --sets or --series, or --demo")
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
    if args.sets or args.series:
        counts = seed(args.sets, env, history_days=args.history_days, series=args.series,
                      repick_frank=args.repick_frank)
        print_counts(counts)
    if args.demo:
        from scripts.seed_demo import seed_demo
        subs = {name: env.cognito.ensure_user(email, group, password)
                for (email, group), name in zip(DEMO_USERS[:2], ("frank", "bob"))}
        now = datetime.now(UTC)
        print("demo:", seed_demo(env.repos, subs, now.date(), int(now.timestamp())))
        from pokemanager.frontpage.refresh import refresh_front_page
        try:
            with httpx.Client() as fp_client:
                print("front page:", refresh_front_page(env.repos, fp_client, int(now.timestamp())))
        except Exception as e:  # noqa: BLE001 - front-page content is best effort; the demo reset must finish
            print("front page refresh failed:", type(e).__name__, file=sys.stderr)
    return 0


def print_counts(counts: dict) -> None:
    print(f"seeded: {counts['cards']} cards, {counts['prices']} placeholder prices, {counts['users']} users, "
          f"{counts['items']} items; {counts['priced']} real prices today, {counts['history']} sample histories, "
          f"{counts['frank_removed']} Frank items removed, {counts['frank_items']} new Frank items")


if __name__ == "__main__":
    sys.exit(main())
