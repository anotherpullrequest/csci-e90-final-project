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
