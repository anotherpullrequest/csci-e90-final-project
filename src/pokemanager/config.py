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
    cognito_domain: str
    cognito_client_id: str
    cognito_user_pool_id: str
    base_url: str
    session_secret: str
    grading_fee_cents: int = 2500
    shipping_cents: int = 1000

    @classmethod
    def from_env(cls) -> "Settings":
        optional = {"kb_id": None}
        values = {}
        for f in fields(cls):
            key = f.name.upper()
            if f.name in optional:
                values[f.name] = os.environ.get(key) or None
            elif f.type is int or f.type == "int":
                values[f.name] = int(os.environ[key]) if key in os.environ else f.default
            else:
                values[f.name] = os.environ[key]
        return cls(**values)
