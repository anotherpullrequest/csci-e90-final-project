"""DynamoDB repositories. Every per-user table is keyed by user_sub so lookups can't cross users."""
import secrets
import time
from dataclasses import asdict
from decimal import Decimal
from types import SimpleNamespace

from boto3.dynamodb.conditions import Attr, Key
from botocore.exceptions import ClientError

from pokemanager.models import (CardPrices, CatalogCard, GradeEstimate, GradingResult, IdentifyResult,
                                InventoryItem, SubScore, Upload)

# name -> (partition key, sort key or None, GSIs as {index_name: partition key}, ttl attribute or None)
TABLE_SPECS: dict[str, tuple[str, str | None, dict[str, str], str | None]] = {
    "catalog": ("card_id", None, {"by_local_id": "local_id"}, None),
    "prices": ("card_id", None, {}, None),
    "uploads": ("user_sub", "upload_id", {}, None),
    "inventory": ("user_sub", "item_id", {}, None),
    "grading": ("user_sub", "item_id", {}, None),
    "sessions": ("sid", None, {}, "expires_at"),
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


def _query_all(table, **kwargs) -> list[dict]:
    items, resp = [], table.query(**kwargs)
    items += resp["Items"]
    while "LastEvaluatedKey" in resp:
        resp = table.query(ExclusiveStartKey=resp["LastEvaluatedKey"], **kwargs)
        items += resp["Items"]
    return items


class _Repo:
    def __init__(self, table_name: str, dynamodb_resource):
        self.table = dynamodb_resource.Table(table_name)


def _card(d: dict) -> CatalogCard:
    d = from_ddb(d)
    return CatalogCard(d["card_id"], d["name"], d["set_id"], d["set_name"], d["local_id"], int(d["set_card_count"]),
                       d.get("image_url"))


class CatalogRepo(_Repo):
    def put_many(self, cards: list[CatalogCard]) -> None:
        with self.table.batch_writer(overwrite_by_pkeys=["card_id"]) as batch:
            for c in cards:
                batch.put_item(Item=to_ddb(asdict(c)))

    def get(self, card_id: str) -> CatalogCard | None:
        item = self.table.get_item(Key={"card_id": card_id}).get("Item")
        return _card(item) if item else None

    def by_local_id(self, local_id: str) -> list[CatalogCard]:
        return [_card(i) for i in _query_all(self.table, IndexName="by_local_id",
                                             KeyConditionExpression=Key("local_id").eq(local_id))]

    def all_cards(self) -> list[CatalogCard]:
        return sorted((_card(i) for i in _scan_all(self.table)), key=lambda c: c.card_id)

    def search(self, q: str, limit: int = 10) -> list[CatalogCard]:
        needle = (q or "").strip().casefold()
        if not needle:
            return []
        return [c for c in self.all_cards() if needle in c.name.casefold()][:limit]


class PricesRepo(_Repo):
    def put(self, p: CardPrices) -> None:
        self.table.put_item(Item=to_ddb({"card_id": p.card_id, "raw_cents": p.raw_cents, "psa_cents": p.psa_cents}))

    def get(self, card_id: str) -> CardPrices | None:
        item = self.table.get_item(Key={"card_id": card_id}).get("Item")
        if not item:
            return None
        d = from_ddb(item)
        return CardPrices(d["card_id"], int(d["raw_cents"]), {int(k): int(v) for k, v in d.get("psa_cents", {}).items()})


class UploadsRepo(_Repo):
    def create(self, user_sub: str, upload_id: str) -> Upload:
        now = int(time.time())
        u = Upload(user_sub, upload_id, "uploaded", None, None, [], None, now)
        self.table.put_item(Item={"user_sub": user_sub, "upload_id": upload_id, "status": "uploaded",
                                  "alternative_ids": [], "created_at": now})
        return u

    def get(self, user_sub: str, upload_id: str) -> Upload | None:
        item = self.table.get_item(Key={"user_sub": user_sub, "upload_id": upload_id}).get("Item")
        if not item:
            return None
        d = from_ddb(item)
        ident = IdentifyResult(**d["identify"]) if d.get("identify") else None
        return Upload(d["user_sub"], d["upload_id"], d["status"], ident, d.get("best_card_id"),
                      list(d.get("alternative_ids", [])), d.get("error"), d.get("created_at"))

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

    def list(self, user_sub: str) -> list[InventoryItem]:
        rows = _query_all(self.table, KeyConditionExpression=Key("user_sub").eq(user_sub))
        return sorted((InventoryItem(**from_ddb(r)) for r in rows), key=lambda i: i.added_at)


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

    def delete(self, sid: str) -> None:
        if sid:
            self.table.delete_item(Key={"sid": sid})


def build_repos(dynamodb_resource, names: dict[str, str]) -> SimpleNamespace:
    classes = {"catalog": CatalogRepo, "prices": PricesRepo, "uploads": UploadsRepo, "inventory": InventoryRepo,
               "grading": GradingRepo, "sessions": SessionsRepo}
    return SimpleNamespace(**{k: cls(names[k], dynamodb_resource) for k, cls in classes.items()})
