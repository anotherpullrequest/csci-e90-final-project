import pytest

from pokemanager.config import Settings

REQUIRED_ENV = {
    "REGION": "us-east-1",
    "BEDROCK_MODEL_ID": "us.anthropic.claude-sonnet-4-6",
    "PHOTOS_BUCKET": "photos",
    "TABLE_CATALOG": "catalog",
    "TABLE_PRICES": "prices",
    "TABLE_UPLOADS": "uploads",
    "TABLE_INVENTORY": "inventory",
    "TABLE_GRADING": "grading",
    "TABLE_SESSIONS": "sessions",
    "COGNITO_DOMAIN": "pokemanager-123.auth.us-east-1.amazoncognito.com",
    "COGNITO_CLIENT_ID": "client",
    "COGNITO_USER_POOL_ID": "us-east-1_abc",
    "BASE_URL": "https://example.cloudfront.net",
    "SESSION_SECRET": "x" * 48,
}


def test_settings_from_env_reads_and_defaults(monkeypatch):
    for k, v in REQUIRED_ENV.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("KB_ID", raising=False)
    s = Settings.from_env()
    assert s.grading_fee_cents == 2500 and s.shipping_cents == 1000
    assert s.kb_id is None
    assert s.photos_bucket == "photos" and s.table_sessions == "sessions"


def test_settings_overrides_fees(monkeypatch):
    for k, v in REQUIRED_ENV.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setenv("GRADING_FEE_CENTS", "3000")
    monkeypatch.setenv("KB_ID", "KB123")
    s = Settings.from_env()
    assert s.grading_fee_cents == 3000 and s.kb_id == "KB123"


def test_settings_missing_required_raises(monkeypatch):
    for k, v in REQUIRED_ENV.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("PHOTOS_BUCKET", raising=False)
    with pytest.raises(KeyError):
        Settings.from_env()
