"""DynamoDB repositories. Every per-user table is keyed by user_sub so lookups can't cross users."""
from __future__ import annotations

import secrets
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from decimal import Decimal
from types import SimpleNamespace

import boto3
from boto3.dynamodb.conditions import Attr, Key
from botocore.exceptions import ClientError

from pokemanager.models import (CardHistory, CardPrices, CatalogCard, GradeEstimate, GradingResult, IdentifyResult,
                                InventoryItem, SubScore, Upload)

# name -> (partition key, sort key or None, GSIs as {index_name: partition key}, ttl attribute or None)
TABLE_SPECS: dict[str, tuple[str, str | None, dict[str, str], str | None]] = {
    "catalog": ("card_id", None, {"by_local_id": "local_id"}, None),
    "prices": ("card_id", None, {}, None),
    "uploads": ("user_sub", "upload_id", {}, None),
    "inventory": ("user_sub", "item_id", {"by_item_id": "item_id"}, None),
    "grading": ("user_sub", "item_id", {}, None),
    "sessions": ("sid", None, {}, "expires_at"),
    "price_history": ("card_id", None, {}, None),
    "listings": ("listing_id", None, {}, None),
    "wallets": ("user_sub", "month", {}, None),
    "market_orders": ("user_sub", "order_id", {}, None),
    "grading_orders": ("user_sub", "order_id", {}, None),
    "shop_orders": ("user_sub", "order_id", {"by_order_id": "order_id"}, None),
    "returns": ("user_sub", "return_id", {}, None),
    "pending_confirmations": ("confirmation_id", None, {"by_user": "user_sub"}, "expires_at"),
    "decisions": ("pk", "sk", {"by_session": "session_id", "by_user": "user_sub"}, "expires_at"),
    "frontpage": ("kind", None, {}, None),
}


def create_tables(resource, names: dict[str, str]) -> None:
    """Create tables for tests and local runs. CDK creates the same shapes in AWS."""
    for logical, (pk, sk, gsis, _ttl) in TABLE_SPECS.items():
        attrs = {pk, *gsis.values()} | ({sk} if sk else set())
        kwargs = dict(
            TableName=names[logical], BillingMode="PAY_PER_REQUEST",
            KeySchema=[{"AttributeName": pk, "KeyType": "HASH"}] + ([{"AttributeName": sk, "KeyType": "RANGE"}] if sk else []),
            AttributeDefinitions=[{"AttributeName": a, "AttributeType": "S"} for a in sorted(attrs)],
        )
        if gsis:
            kwargs["GlobalSecondaryIndexes"] = [
                {"IndexName": idx, "KeySchema": [{"AttributeName": attr, "KeyType": "HASH"}],
                 "Projection": {"ProjectionType": "ALL"}} for idx, attr in gsis.items()]
        resource.create_table(**kwargs)


def to_ddb(value):
    if isinstance(value, float):
        return Decimal(str(value))
    if isinstance(value, dict):
        return {str(k): to_ddb(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [to_ddb(v) for v in value]
    return value


def from_ddb(value):
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    if isinstance(value, dict):
        return {k: from_ddb(v) for k, v in value.items()}
    if isinstance(value, list):
        return [from_ddb(v) for v in value]
    return value


def _scan_all(table, **kwargs) -> list[dict]:
    items, resp = [], table.scan(**kwargs)
    items += resp["Items"]
    while "LastEvaluatedKey" in resp:
        resp = table.scan(ExclusiveStartKey=resp["LastEvaluatedKey"], **kwargs)
        items += resp["Items"]
    return items


def _chunked_batch_get(client, table_name: str, key: str, ids, wrap) -> list[dict]:
    """BatchGetItem in chunks of 100, chunks in parallel, retrying UnprocessedKeys. `wrap` builds a key value."""
    ids = list(dict.fromkeys(ids))
    chunks = [ids[i:i + 100] for i in range(0, len(ids), 100)]

    def fetch(chunk: list[str]) -> list[dict]:
        items, request = [], {table_name: {"Keys": [{key: wrap(v)} for v in chunk]}}
        while request:
            resp = client.batch_get_item(RequestItems=request)
            items += resp["Responses"].get(table_name, [])
            request = resp.get("UnprocessedKeys") or None
        return items

    if len(chunks) < 2:
        return fetch(chunks[0]) if chunks else []
    with ThreadPoolExecutor(min(8, len(chunks))) as pool:
        return [item for items in pool.map(fetch, chunks) for item in items]


def _batch_get(resource, table_name: str, key: str, ids) -> list[dict]:
    """Items as the resource API gives them (numbers as Decimal); the resource's client converts both ways."""
    return _chunked_batch_get(resource.meta.client, table_name, key, ids, lambda v: v)


def _batch_get_raw(resource, table_name: str, key: str, ids) -> list[dict]:
    """Items in DynamoDB JSON ({"N": "123"}), read with a plain client, for callers that parse them themselves."""
    return _chunked_batch_get(_raw_client(resource), table_name, key, ids, lambda v: {"S": v})


_RAW_CLIENTS: dict[int, object] = {}


def _raw_client(resource):
    """A client on the resource's region and endpoint without its attribute-value transformations."""
    hl = resource.meta.client
    if id(resource) not in _RAW_CLIENTS:
        _RAW_CLIENTS[id(resource)] = boto3.client("dynamodb", region_name=hl.meta.region_name,
                                                  endpoint_url=hl.meta.endpoint_url, config=hl.meta.config)
    return _RAW_CLIENTS[id(resource)]


def _query_all(table, **kwargs) -> list[dict]:
    items, resp = [], table.query(**kwargs)
    items += resp["Items"]
    while "LastEvaluatedKey" in resp:
        resp = table.query(ExclusiveStartKey=resp["LastEvaluatedKey"], **kwargs)
        items += resp["Items"]
    return items


class _Repo:
    def __init__(self, table_name: str, dynamodb_resource):
        self.resource = dynamodb_resource
        self.table = dynamodb_resource.Table(table_name)


def _card(d: dict) -> CatalogCard:
    d = from_ddb(d)
    return CatalogCard(d["card_id"], d["name"], d["set_id"], d["set_name"], d["local_id"], int(d["set_card_count"]),
                       d.get("image_url"), d.get("series_id"), d.get("series_name"), d.get("release_date"),
                       d.get("rarity"))


class CatalogRepo(_Repo):
    def put_many(self, cards: list[CatalogCard]) -> None:
        with self.table.batch_writer(overwrite_by_pkeys=["card_id"]) as batch:
            for c in cards:
                batch.put_item(Item=to_ddb(asdict(c)))

    def get(self, card_id: str) -> CatalogCard | None:
        item = self.table.get_item(Key={"card_id": card_id}).get("Item")
        return _card(item) if item else None

    def get_many(self, card_ids) -> dict[str, CatalogCard]:
        ids = sorted(set(card_ids))
        return {d["card_id"]: _card(d) for d in _batch_get(self.resource, self.table.name, "card_id", ids)} if ids else {}

    def by_local_id(self, local_id: str) -> list[CatalogCard]:
        return [_card(i) for i in _query_all(self.table, IndexName="by_local_id",
                                             KeyConditionExpression=Key("local_id").eq(local_id))]

    def all_cards(self) -> list[CatalogCard]:
        return sorted((_card(i) for i in _scan_all(self.table)), key=lambda c: c.card_id)

    def set_rarity(self, card_id: str, rarity: str) -> None:
        """Only the rarity; the row must exist (cards come from the seed, rarity from the daily refresh)."""
        self.table.update_item(Key={"card_id": card_id}, UpdateExpression="SET rarity = :r",
                               ConditionExpression="attribute_exists(card_id)", ExpressionAttributeValues={":r": rarity})

    def search(self, q: str, limit: int = 10) -> list[CatalogCard]:
        needle = (q or "").strip().casefold()
        if not needle:
            return []
        return [c for c in self.all_cards() if needle in c.name.casefold()][:limit]


class PricesRepo(_Repo):
    def put(self, p: CardPrices) -> None:
        self.table.put_item(Item=to_ddb({"card_id": p.card_id, "raw_cents": p.raw_cents, "psa_cents": p.psa_cents,
                                         "pinned": p.pinned}))

    def set_raw(self, card_id: str, raw_cents: int) -> None:
        """Update the raw price only; an existing psa_cents is never changed."""
        self.table.update_item(Key={"card_id": card_id},
                               UpdateExpression="SET raw_cents = :r, psa_cents = if_not_exists(psa_cents, :empty)",
                               ExpressionAttributeValues={":r": raw_cents, ":empty": {}})

    def get(self, card_id: str) -> CardPrices | None:
        item = self.table.get_item(Key={"card_id": card_id}).get("Item")
        return _prices(item) if item else None

    def pinned_ids(self) -> set[str]:
        return {i["card_id"] for i in _scan_all(self.table, FilterExpression=Attr("pinned").eq(True),
                                                ProjectionExpression="card_id")}

    def get_many(self, card_ids) -> dict[str, CardPrices]:
        return {p.card_id: p for p in map(_prices, _batch_get(self.resource, self.table.name, "card_id", card_ids))}


def _prices(item: dict) -> CardPrices:
    d = from_ddb(item)
    return CardPrices(d["card_id"], int(d["raw_cents"]), {int(k): int(v) for k, v in d.get("psa_cents", {}).items()},
                      bool(d.get("pinned", False)))


def _history(item: dict) -> CardHistory:
    d = from_ddb(item)
    return CardHistory(d["card_id"], {k: int(v) for k, v in d.get("points", {}).items()}, d.get("sample_until"),
                       d.get("variant"))


def _cents(n: str) -> int:
    return int(n) if n.isdigit() else int(float(n))


def _history_raw(item: dict) -> CardHistory:
    """Parse a DynamoDB-JSON history row without going through Decimal: a chart reads hundreds of rows with
    hundreds of points each, and Decimal parsing dominated the request. Date keys are interned since every
    card repeats the same ones."""
    points = {sys.intern(d): _cents(v["N"]) for d, v in item.get("points", {}).get("M", {}).items()}
    return CardHistory(item["card_id"]["S"], points, item.get("sample_until", {}).get("S"),
                       item.get("variant", {}).get("S"))


class FrontPageRepo(_Repo):
    """Daily front-page content: one row per kind (news, drops, shops#boston) with its items and fetch time."""

    def get(self, kind: str) -> dict | None:
        item = self.table.get_item(Key={"kind": kind}).get("Item")
        return from_ddb(item) if item else None

    def put(self, kind: str, items: list[dict], fetched_at: int) -> None:
        self.table.put_item(Item=to_ddb({"kind": kind, "items": items, "fetched_at": fetched_at}))


class PriceHistoryRepo(_Repo):
    """One item per card: `points` maps "YYYY-MM-DD" to cents; dates after `sample_until` are real."""

    def get(self, card_id: str) -> CardHistory | None:
        item = self.table.get_item(Key={"card_id": card_id}).get("Item")
        return _history(item) if item else None

    def get_many(self, card_ids) -> dict[str, CardHistory]:
        rows = _batch_get_raw(self.resource, self.table.name, "card_id", card_ids)
        return {h.card_id: h for h in map(_history_raw, rows)}

    def put_point(self, card_id: str, day: str, cents: int, variant: str | None = None) -> None:
        """Set one date. DynamoDB can't SET points.<d> before `points` exists, so create the map if needed."""
        extra, values = ("", {}) if variant is None else (", variant = :v", {":v": variant})
        for attempt in range(2):
            try:
                self.table.update_item(Key={"card_id": card_id}, UpdateExpression="SET points.#d = :c" + extra,
                                       ConditionExpression=Attr("points").exists(),
                                       ExpressionAttributeNames={"#d": day},
                                       ExpressionAttributeValues={":c": cents, **values})
                return
            except ClientError as e:
                if e.response["Error"]["Code"] != "ConditionalCheckFailedException":
                    raise
            try:
                self.table.update_item(Key={"card_id": card_id}, UpdateExpression="SET points = :m" + extra,
                                       ConditionExpression=Attr("points").not_exists(),
                                       ExpressionAttributeValues={":m": {day: cents}, **values})
                return
            except ClientError as e:
                if e.response["Error"]["Code"] != "ConditionalCheckFailedException" or attempt:
                    raise

    def put_sample(self, card_id: str, points: dict[str, int], sample_until: str) -> None:
        """Write sample points up to `sample_until`; real points (after the old sample_until) always win."""
        old = self.get(card_id)
        real = {} if old is None else {d: c for d, c in old.points.items()
                                       if old.sample_until is None or d > old.sample_until}
        merged = {d: c for d, c in points.items() if d <= sample_until and d not in real} | real
        item = {"card_id": card_id, "points": merged, "sample_until": sample_until}
        if old and old.variant:
            item["variant"] = old.variant
        self.table.put_item(Item=to_ddb(item))


def _to_upload(d: dict) -> Upload:
    ident = IdentifyResult(**d["identify"]) if d.get("identify") else None
    return Upload(d["user_sub"], d["upload_id"], d["status"], ident, d.get("best_card_id"),
                  list(d.get("alternative_ids", [])), d.get("error"), d.get("created_at"))


class UploadsRepo(_Repo):
    def create(self, user_sub: str, upload_id: str) -> Upload:
        now = int(time.time())
        u = Upload(user_sub, upload_id, "uploaded", None, None, [], None, now)
        self.table.put_item(Item={"user_sub": user_sub, "upload_id": upload_id, "status": "uploaded",
                                  "alternative_ids": [], "created_at": now})
        return u

    def get(self, user_sub: str, upload_id: str) -> Upload | None:
        item = self.table.get_item(Key={"user_sub": user_sub, "upload_id": upload_id}).get("Item")
        return _to_upload(from_ddb(item)) if item else None

    def list(self, user_sub: str) -> list[Upload]:
        """Every upload of one user, newest first (for the Live tab's history)."""
        rows = _query_all(self.table, KeyConditionExpression=Key("user_sub").eq(user_sub))
        return sorted((_to_upload(from_ddb(r)) for r in rows), key=lambda u: u.created_at or 0, reverse=True)

    def set_status(self, user_sub: str, upload_id: str, status: str, error: str | None = None,
                   unless: tuple[str, ...] = ()) -> bool:
        """Set the status. With `unless`, do nothing (return False) if the current status is one of those."""
        kwargs = {}
        if unless:
            kwargs["ConditionExpression"] = Attr("status").exists() & ~Attr("status").is_in(list(unless))
        try:
            self.table.update_item(Key={"user_sub": user_sub, "upload_id": upload_id},
                                   UpdateExpression="SET #s = :s, #e = :e",
                                   ExpressionAttributeNames={"#s": "status", "#e": "error"},
                                   ExpressionAttributeValues={":s": status, ":e": error}, **kwargs)
        except ClientError as e:
            if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
                return False
            raise
        return True

    def save_identify(self, user_sub: str, upload_id: str, ident: IdentifyResult, best_card_id: str | None,
                      alternative_ids: list[str]) -> None:
        self.table.update_item(Key={"user_sub": user_sub, "upload_id": upload_id},
                               UpdateExpression="SET identify = :i, best_card_id = :b, alternative_ids = :a",
                               ExpressionAttributeValues=to_ddb({":i": asdict(ident), ":b": best_card_id,
                                                                 ":a": list(alternative_ids)}))


class InventoryRepo(_Repo):
    def add(self, item: InventoryItem) -> None:
        self.table.put_item(Item=to_ddb(asdict(item)))

    def get(self, user_sub: str, item_id: str) -> InventoryItem | None:
        item = self.table.get_item(Key={"user_sub": user_sub, "item_id": item_id}).get("Item")
        return InventoryItem(**from_ddb(item)) if item else None

    def delete(self, user_sub: str, item_id: str) -> None:
        self.table.delete_item(Key={"user_sub": user_sub, "item_id": item_id})

    def find(self, item_id: str) -> InventoryItem | None:
        """Look an item up by id across users (for ownership checks)."""
        rows = _query_all(self.table, IndexName="by_item_id", KeyConditionExpression=Key("item_id").eq(item_id))
        return InventoryItem(**from_ddb(rows[0])) if rows else None

    def set_at_grader(self, user_sub: str, item_id: str) -> None:
        self.table.update_item(Key={"user_sub": user_sub, "item_id": item_id}, UpdateExpression="SET at_grader = :t",
                               ExpressionAttributeValues={":t": True})

    def list(self, user_sub: str) -> list[InventoryItem]:
        rows = _query_all(self.table, KeyConditionExpression=Key("user_sub").eq(user_sub))
        return sorted((InventoryItem(**from_ddb(r)) for r in rows), key=lambda i: i.added_at)

    def all_card_ids(self) -> set[str]:
        """Every card anyone owns (one scan, card_id only): what the value charts will ask for."""
        return {d["card_id"] for d in _scan_all(self.table, ProjectionExpression="card_id")}


def _estimate(d: dict) -> GradeEstimate:
    return GradeEstimate(
        d["centering_lr"], d["centering_tb"], SubScore(float(d["centering"]["score"]), d["centering"]["note"]),
        SubScore(float(d["corners"]["score"]), d["corners"]["note"]), SubScore(float(d["edges"]["score"]), d["edges"]["note"]),
        SubScore(float(d["surface"]["score"]), d["surface"]["note"]),
        {int(k): float(v) for k, v in d["grade_probabilities"].items()},
        int(d["grade_low"]), int(d["grade_high"]), float(d["confidence"]))


class GradingRepo(_Repo):
    def put(self, user_sub: str, item_id: str, est: GradeEstimate, result: GradingResult | None) -> None:
        self.table.put_item(Item=to_ddb({"user_sub": user_sub, "item_id": item_id, "estimate": asdict(est),
                                         "result": asdict(result) if result else None}))

    def get(self, user_sub: str, item_id: str) -> tuple[GradeEstimate, GradingResult | None] | None:
        item = self.table.get_item(Key={"user_sub": user_sub, "item_id": item_id}).get("Item")
        if not item:
            return None
        d = from_ddb(item)
        res = d.get("result")
        return _estimate(d["estimate"]), (GradingResult(**{**res, "worth_it": bool(res["worth_it"])}) if res else None)

    def results(self, user_sub: str) -> dict[str, dict]:
        """item_id -> stored GradingResult fields, for rows that have a result."""
        rows = _query_all(self.table, KeyConditionExpression=Key("user_sub").eq(user_sub))
        return {r["item_id"]: r["result"] for r in map(from_ddb, rows) if r.get("result")}


class SessionsRepo(_Repo):
    def create(self, data: dict, ttl_seconds: int = 28800) -> str:
        sid = secrets.token_urlsafe(32)
        self.table.put_item(Item=to_ddb({"sid": sid, "data": data, "expires_at": int(time.time()) + ttl_seconds}))
        return sid

    def get(self, sid: str) -> dict | None:
        if not sid:
            return None
        item = self.table.get_item(Key={"sid": sid}).get("Item")
        if not item or int(item["expires_at"]) <= time.time():
            return None
        return from_ddb(item["data"])

    def update(self, sid: str, data: dict) -> None:
        self.table.update_item(Key={"sid": sid}, UpdateExpression="SET #d = :d", ExpressionAttributeNames={"#d": "data"},
                               ExpressionAttributeValues={":d": to_ddb(data)})

    def delete(self, sid: str) -> None:
        if sid:
            self.table.delete_item(Key={"sid": sid})


def build_repos(dynamodb_resource, names: dict[str, str]) -> SimpleNamespace:
    from pokemanager.repos import market

    classes = {"catalog": CatalogRepo, "prices": PricesRepo, "uploads": UploadsRepo, "inventory": InventoryRepo,
               "grading": GradingRepo, "sessions": SessionsRepo, "price_history": PriceHistoryRepo,
               "listings": market.ListingsRepo, "wallets": market.WalletsRepo,
               "market_orders": market.MarketOrdersRepo, "grading_orders": market.GradingOrdersRepo,
               "shop_orders": market.ShopOrdersRepo, "returns": market.ReturnsRepo,
               "pending_confirmations": market.ConfirmationsRepo, "decisions": market.DecisionsRepo,
               "frontpage": FrontPageRepo}
    return SimpleNamespace(**{k: cls(names[k], dynamodb_resource) for k, cls in classes.items() if k in names})
