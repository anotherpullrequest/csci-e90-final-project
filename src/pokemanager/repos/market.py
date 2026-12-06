"""Repos for the simulated marketplace, wallets, orders, confirmations and decision records."""
import json
import time
import uuid
from collections import defaultdict
from datetime import datetime, timezone

from boto3.dynamodb.conditions import Attr, Key
from botocore.exceptions import ClientError

from pokemanager.repos.tables import _query_all, _Repo, _scan_all, from_ddb, to_ddb

BUDGET_CENTS = 50000
CONFIRM_TTL = 600
STASH_TTL = 300


def month_of(epoch: int) -> str:
    return datetime.fromtimestamp(epoch, timezone.utc).strftime("%Y-%m")


def _conditional(fn) -> bool:
    try:
        fn()
        return True
    except ClientError as e:
        if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
            return False
        raise


def _new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:12]}"


class ListingsRepo(_Repo):
    def put(self, d: dict) -> None:
        self.table.put_item(Item=to_ddb({"status": "active", **d}))

    def get(self, listing_id: str) -> dict | None:
        item = self.table.get_item(Key={"listing_id": listing_id}).get("Item")
        return from_ddb(item) if item else None

    def all(self) -> list[dict]:
        return sorted((from_ddb(i) for i in _scan_all(self.table)), key=lambda d: d["listing_id"])

    def active(self) -> list[dict]:
        return [d for d in self.all() if d.get("status") == "active"]

    def delete(self, listing_id: str) -> None:
        self.table.delete_item(Key={"listing_id": listing_id})

    def mark_sold(self, listing_id: str) -> bool:
        return _conditional(lambda: self.table.update_item(
            Key={"listing_id": listing_id}, UpdateExpression="SET #s = :sold",
            ConditionExpression=Attr("status").eq("active"), ExpressionAttributeNames={"#s": "status"},
            ExpressionAttributeValues={":sold": "sold"}))


class WalletsRepo(_Repo):
    def get(self, user_sub: str, month: str) -> dict:
        item = self.table.get_item(Key={"user_sub": user_sub, "month": month}).get("Item")
        base = {"user_sub": user_sub, "month": month, "budget_cents": BUDGET_CENTS, "spent_cents": 0, "credit_cents": 0}
        return {**base, **from_ddb(item)} if item else base

    def budget_left(self, user_sub: str, month: str) -> int:
        w = self.get(user_sub, month)
        return int(w["budget_cents"]) + int(w["credit_cents"]) - int(w["spent_cents"])

    def put(self, d: dict) -> None:
        self.table.put_item(Item=to_ddb({"budget_cents": BUDGET_CENTS, "spent_cents": 0, "credit_cents": 0, **d}))

    def _add(self, user_sub: str, month: str, field: str, cents: int) -> None:
        self.table.update_item(
            Key={"user_sub": user_sub, "month": month},
            UpdateExpression="SET budget_cents = if_not_exists(budget_cents, :b), #f = if_not_exists(#f, :z) + :c, "
                             "#o = if_not_exists(#o, :z)",
            ExpressionAttributeNames={"#f": field, "#o": "credit_cents" if field == "spent_cents" else "spent_cents"},
            ExpressionAttributeValues={":b": BUDGET_CENTS, ":z": 0, ":c": cents})

    def spend(self, user_sub: str, month: str, cents: int) -> None:
        self._add(user_sub, month, "spent_cents", cents)

    def credit(self, user_sub: str, month: str, cents: int) -> None:
        self._add(user_sub, month, "credit_cents", cents)

    def delete(self, user_sub: str, month: str) -> None:
        self.table.delete_item(Key={"user_sub": user_sub, "month": month})


class _UserRows(_Repo):
    sk = "order_id"

    def list(self, user_sub: str) -> list[dict]:
        rows = _query_all(self.table, KeyConditionExpression=Key("user_sub").eq(user_sub))
        return [from_ddb(r) for r in rows]

    def all(self) -> "list[dict]":  # quoted: `list` is a method name in this class
        return [from_ddb(r) for r in _scan_all(self.table)]

    def clear(self, user_sub: str) -> None:
        for r in self.list(user_sub):
            self.table.delete_item(Key={"user_sub": user_sub, self.sk: r[self.sk]})


class MarketOrdersRepo(_UserRows):
    def add(self, user_sub: str, d: dict) -> str:
        oid = _new_id("MO")
        self.table.put_item(Item=to_ddb({**d, "user_sub": user_sub, "order_id": oid}))
        return oid


class GradingOrdersRepo(_UserRows):
    def add(self, user_sub: str, item_id: str, now: int) -> str:
        oid = _new_id("GO")
        self.table.put_item(Item={"user_sub": user_sub, "order_id": oid, "item_id": item_id, "created_at": now,
                                  "month": month_of(now)})
        return oid

    def count_month(self, user_sub: str, month: str) -> int:
        return sum(1 for r in self.list(user_sub) if r.get("month") == month)


class ShopOrdersRepo(_UserRows):
    def put(self, d: dict) -> None:
        self.table.put_item(Item=to_ddb(d))

    def list(self, user_sub: str) -> list[dict]:
        return sorted(super().list(user_sub), key=lambda o: o.get("ordered_at", ""), reverse=True)

    def find(self, order_id: str) -> dict | None:
        rows = _query_all(self.table, IndexName="by_order_id", KeyConditionExpression=Key("order_id").eq(order_id))
        return from_ddb(rows[0]) if rows else None

    def mark_returned(self, user_sub: str, order_id: str, item_id: str) -> None:
        item = self.table.get_item(Key={"user_sub": user_sub, "order_id": order_id}).get("Item")
        if not item:
            return
        order = from_ddb(item)
        for it in order["items"]:
            if it["item_id"] == item_id:
                it["returned"] = True
        self.put(order)


class ReturnsRepo(_UserRows):
    sk = "return_id"

    def add(self, user_sub: str, d: dict) -> str | None:
        """One return per order item: the id is order#item and the write is conditional. None if already returned."""
        rid = f"{d['order_id']}#{d['item_id']}"
        ok = _conditional(lambda: self.table.put_item(
            Item=to_ddb({**d, "user_sub": user_sub, "return_id": rid}),
            ConditionExpression=Attr("return_id").not_exists()))
        return rid if ok else None


def _args_key(args: dict) -> str:
    return json.dumps(args, sort_keys=True, separators=(",", ":"))


class ConfirmationsRepo(_Repo):
    def create(self, user_sub: str, tool: str, args: dict, amount_cents: int, now: int) -> str:
        cid = str(uuid.uuid4())
        self.table.put_item(Item=to_ddb({"confirmation_id": cid, "user_sub": user_sub, "tool": tool,
                                         "args": _args_key(args), "amount_cents": amount_cents, "status": "pending",
                                         "created_at": now, "expires_at": now + CONFIRM_TTL}))
        return cid

    def get(self, confirmation_id: str) -> dict | None:
        item = self.table.get_item(Key={"confirmation_id": confirmation_id}).get("Item")
        if not item:
            return None
        d = from_ddb(item)
        return {**d, "args": json.loads(d["args"])}

    def confirm(self, confirmation_id: str, user_sub: str, now: int) -> bool:
        return _conditional(lambda: self.table.update_item(
            Key={"confirmation_id": confirmation_id}, UpdateExpression="SET #s = :c",
            ConditionExpression=Attr("status").eq("pending") & Attr("user_sub").eq(user_sub)
            & Attr("expires_at").gt(now),
            ExpressionAttributeNames={"#s": "status"}, ExpressionAttributeValues={":c": "confirmed"}))

    def consume(self, user_sub: str, tool: str, args: dict, now: int) -> str | None:
        """Use a confirmed, unexpired confirmation matching (user, tool, args) exactly once."""
        key = _args_key(args)
        rows = _query_all(self.table, IndexName="by_user", KeyConditionExpression=Key("user_sub").eq(user_sub))
        for r in rows:
            if r.get("status") != "confirmed" or r["tool"] != tool or r["args"] != key or int(r["expires_at"]) <= now:
                continue
            cid = r["confirmation_id"]
            if _conditional(lambda: self.table.update_item(
                    Key={"confirmation_id": cid}, UpdateExpression="SET #s = :u",
                    ConditionExpression=Attr("status").eq("confirmed"), ExpressionAttributeNames={"#s": "status"},
                    ExpressionAttributeValues={":u": "used"})):
                return cid
        return None

    def clear(self, user_sub: str) -> None:
        for r in _query_all(self.table, IndexName="by_user", KeyConditionExpression=Key("user_sub").eq(user_sub)):
            self.table.delete_item(Key={"confirmation_id": r["confirmation_id"]})


class DecisionsRepo(_Repo):
    """Decision rows (pk=user#<sub>, sk=<ts>#<call_id>) plus short-lived request→response stashes."""

    def stash(self, call_key: str, data: dict, now: int) -> None:
        self.table.put_item(Item={"pk": f"stash#{call_key}", "sk": "-", "data": json.dumps(data),
                                  "expires_at": now + STASH_TTL})

    def pop_stash(self, call_key: str) -> dict | None:
        resp = self.table.delete_item(Key={"pk": f"stash#{call_key}", "sk": "-"}, ReturnValues="ALL_OLD")
        old = resp.get("Attributes")
        return json.loads(old["data"]) if old else None

    def record(self, row: dict) -> None:
        ts = int(row.get("ts") or time.time())
        # time.time_ns() keeps insertion order within a second; the random tail makes collisions impossible.
        item = {**row, "ts": ts, "pk": f"user#{row['user_sub']}",
                "sk": f"{ts:012d}#{time.time_ns():020d}#{uuid.uuid4().hex[:6]}"}
        if not item.get("session_id"):
            item["session_id"] = "none"
        self.table.put_item(Item=to_ddb(item))

    def get(self, user_sub: str, sk: str) -> dict | None:
        item = self.table.get_item(Key={"pk": f"user#{user_sub}", "sk": sk}).get("Item")
        return from_ddb(item) if item else None

    def _user_rows(self, user_sub: str) -> list[dict]:
        rows = _query_all(self.table, KeyConditionExpression=Key("pk").eq(f"user#{user_sub}"))
        return [from_ddb(r) for r in rows]

    def recent(self, user_sub: str, limit: int = 30) -> list[dict]:
        """One user's decision rows, newest first (for the Live tab's history)."""
        return sorted(self._user_rows(user_sub), key=lambda r: (int(r["ts"]), r["sk"]), reverse=True)[:limit]

    def all_rows(self) -> list[dict]:
        return [from_ddb(r) for r in _scan_all(self.table) if str(r["pk"]).startswith("user#")]

    def users(self, rows: list[dict] | None = None) -> list[dict]:
        agg: dict[str, dict] = defaultdict(lambda: {"sessions": set(), "allow": 0, "deny": 0, "error": 0, "last": 0})
        for r in self.all_rows() if rows is None else rows:
            a = agg[r["user_sub"]]
            a["sessions"].add(r.get("session_id"))
            a[r.get("decision", "error")] = a.get(r.get("decision", "error"), 0) + 1
            a["last"] = max(a["last"], int(r["ts"]))
        out = [{"user_sub": u, **{**a, "sessions": len(a["sessions"])}} for u, a in agg.items()]
        return sorted(out, key=lambda d: d["last"], reverse=True)

    def sessions(self, user_sub: str) -> list[dict]:
        agg: dict[str, dict] = {}
        for r in self._user_rows(user_sub):
            s = agg.setdefault(r.get("session_id"), {"session_id": r.get("session_id"), "started": r["ts"],
                                                     "last": r["ts"], "calls": 0, "denies": 0})
            s["started"], s["last"] = min(s["started"], r["ts"]), max(s["last"], r["ts"])
            s["calls"] += 1
            s["denies"] += r.get("decision") == "deny"
        return sorted(agg.values(), key=lambda d: d["last"], reverse=True)

    def session(self, user_sub: str, session_id: str) -> list[dict]:
        rows = [r for r in self._user_rows(user_sub) if r.get("session_id") == session_id]
        return sorted(rows, key=lambda r: (r["ts"], r["sk"]))
