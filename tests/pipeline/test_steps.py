import json

from pokemanager.pipeline import handlers
from pokemanager.pipeline.steps import run_fail, run_grade, run_identify


def test_identify_then_grade_reaches_ready(deps):
    out = run_identify("ash", "u1", deps)
    assert out == {"user_sub": "ash", "upload_id": "u1", "card_id": "sv03.5-199", "skipped": False}
    u = deps.repos.uploads.get("ash", "u1")
    assert u.status == "grading" and u.best_card_id == "sv03.5-199" and u.alternative_ids == ["sv04-199"]
    run_grade("ash", "u1", out["card_id"], deps)
    assert deps.repos.uploads.get("ash", "u1").status == "ready"
    est, res = deps.repos.grading.get("ash", "u1")
    assert (est.grade_low, est.grade_high) == (8, 9)
    assert res.est_gain_cents == 9000


def test_identify_no_match_still_ready(deps_unknown_card):
    out = run_identify("ash", "u1", deps_unknown_card)
    assert out["card_id"] is None
    run_grade("ash", "u1", out["card_id"], deps_unknown_card)
    assert deps_unknown_card.repos.uploads.get("ash", "u1").status == "ready"
    assert deps_unknown_card.repos.grading.get("ash", "u1")[1] is None


def test_grade_without_prices_has_no_result(deps):
    run_grade("ash", "u1", "sv04-199", deps)
    assert deps.repos.grading.get("ash", "u1")[1] is None


def test_fail_handler_marks_failed(deps):
    run_fail("ash", "u1", "VisionError: no tool use" * 50, deps)
    u = deps.repos.uploads.get("ash", "u1")
    assert u.status == "failed" and len(u.error) == 300


def test_handlers_end_to_end(deps, monkeypatch):
    monkeypatch.setattr(handlers, "_deps", lambda: deps)
    event = {"detail": {"bucket": {"name": "photos"}, "object": {"key": "photos/ash/u1/manifest.json"}}}
    out = handlers.identify_handler(event, None)
    handlers.grade_handler(out, None)
    assert deps.repos.uploads.get("ash", "u1").status == "ready"


def test_fail_handler_accepts_state_machine_input(deps, monkeypatch):
    monkeypatch.setattr(handlers, "_deps", lambda: deps)
    cause = json.dumps({"errorMessage": "could not decode image", "errorType": "ImageError"})
    raw_event = {"detail": {"object": {"key": "photos/ash/u1/manifest.json"}}, "error": {"Error": "ImageError", "Cause": cause}}
    handlers.fail_handler(raw_event, None)
    u = deps.repos.uploads.get("ash", "u1")
    assert u.status == "failed" and "could not decode image" in u.error
    handlers.fail_handler({"user_sub": "ash", "upload_id": "u1", "error": {"Cause": "x"}}, None)
    assert deps.repos.uploads.get("ash", "u1").error == "x"


def test_duplicate_event_after_confirm_is_ignored(deps):
    out = run_identify("ash", "u1", deps)
    run_grade("ash", "u1", out["card_id"], deps)
    deps.repos.uploads.set_status("ash", "u1", "confirmed")
    before = deps.repos.grading.get("ash", "u1")
    again = run_identify("ash", "u1", deps)
    assert again["skipped"] is True
    run_grade("ash", "u1", again["card_id"], deps)
    run_fail("ash", "u1", "late failure", deps)
    assert deps.repos.uploads.get("ash", "u1").status == "confirmed"
    assert deps.repos.grading.get("ash", "u1") == before


def test_grade_handler_skips_skipped(deps, monkeypatch):
    monkeypatch.setattr(handlers, "_deps", lambda: deps)
    out = handlers.grade_handler({"user_sub": "ash", "upload_id": "u1", "card_id": None, "skipped": True}, None)
    assert out["status"] == "skipped" and deps.repos.grading.get("ash", "u1") is None


def test_bedrock_client_uses_adaptive_retries(aws, monkeypatch):
    from pokemanager.pipeline.steps import Deps
    from tests.config_env import REQUIRED_ENV
    for k, v in REQUIRED_ENV.items():
        monkeypatch.setenv(k, v)
    d = Deps.from_env()
    assert d.bedrock.meta.config.retries["mode"] == "adaptive"
    assert d.bedrock.meta.config.read_timeout >= 90
