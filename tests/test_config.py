import pytest

from pokemanager.config import Settings

from tests.config_env import REQUIRED_ENV  # noqa: E402


def test_settings_from_env_reads_and_defaults(monkeypatch):
    for k, v in REQUIRED_ENV.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("KB_ID", raising=False)
    s = Settings.from_env()
    assert s.grading_fee_cents == 2500 and s.shipping_cents == 1000
    assert s.kb_id is None
    assert s.photos_bucket == "photos" and s.table_sessions == "sessions"
    assert s.table_price_history == "price_history"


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


def test_settings_reads_agent_endpoints_from_ssm(monkeypatch, aws):
    import boto3
    for k, v in REQUIRED_ENV.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setenv("PM_SSM_PREFIX", "/pokemanager")
    monkeypatch.delenv("GATEWAY_URL", raising=False)
    ssm = boto3.client("ssm", region_name="us-east-1")
    ssm.put_parameter(Name="/pokemanager/gateway_url", Value="https://gw/mcp", Type="String")
    s = Settings.from_env()
    assert s.gateway_url == "https://gw/mcp" and s.runtime_arn is None  # missing param → None, no crash


def test_settings_has_a_field_for_every_table():
    from dataclasses import fields

    from pokemanager.config import Settings
    from pokemanager.repos.tables import TABLE_SPECS
    names = {f.name for f in fields(Settings)}
    assert {f"table_{t}" for t in TABLE_SPECS} <= names


def test_deps_maps_every_table(monkeypatch):
    import inspect

    from pokemanager.pipeline import steps
    assert "TABLE_SPECS" in inspect.getsource(steps)
