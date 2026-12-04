"""Settings loaded from environment variables (field names upper-cased)."""
import os
from dataclasses import dataclass, fields


@dataclass(frozen=True)
class Settings:
    region: str
    bedrock_model_id: str
    kb_id: str | None
    photos_bucket: str
    table_catalog: str
    table_prices: str
    table_uploads: str
    table_inventory: str
    table_grading: str
    table_sessions: str
    table_price_history: str
    table_listings: str
    table_wallets: str
    table_market_orders: str
    table_grading_orders: str
    table_shop_orders: str
    table_returns: str
    table_pending_confirmations: str
    table_decisions: str
    table_frontpage: str
    cognito_domain: str
    cognito_client_id: str
    cognito_user_pool_id: str
    base_url: str
    session_secret: str
    grading_fee_cents: int = 2500
    shipping_cents: int = 1000
    gateway_url: str | None = None
    runtime_arn: str | None = None

    @classmethod
    def from_env(cls) -> "Settings":
        optional = {"kb_id": None, "gateway_url": None, "runtime_arn": None}
        values = {}
        for f in fields(cls):
            key = f.name.upper()
            if f.name in optional:
                values[f.name] = os.environ.get(key) or None
            elif f.type is int or f.type == "int":
                values[f.name] = int(os.environ[key]) if key in os.environ else f.default
            else:
                values[f.name] = os.environ[key]
        prefix = os.environ.get("PM_SSM_PREFIX")
        if prefix and not (values["gateway_url"] and values["runtime_arn"]):
            values |= {k: values[k] or _ssm(f"{prefix}/{k}", values["region"]) for k in ("gateway_url", "runtime_arn")}
        return cls(**values)


def _ssm(name: str, region: str) -> str | None:
    """Read one SSM parameter (written by the Agent stack); None if it doesn't exist yet."""
    import boto3
    try:
        return boto3.client("ssm", region_name=region).get_parameter(Name=name)["Parameter"]["Value"]
    except Exception:  # noqa: BLE001 - the site works without the assistant
        return None
