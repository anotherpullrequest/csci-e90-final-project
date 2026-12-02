"""Lambda entry points for the photo pipeline state machine."""
import json
import logging
from functools import cache

from pokemanager.pipeline.keys import parse_manifest_key
from pokemanager.pipeline.steps import Deps, run_fail, run_grade, run_identify

log = logging.getLogger()
log.setLevel(logging.INFO)


@cache
def _deps() -> Deps:
    return Deps.from_env()


def identify_handler(event, ctx):
    user_sub, upload_id = parse_manifest_key(event["detail"]["object"]["key"])
    log.info("identify upload=%s", upload_id)
    return run_identify(user_sub, upload_id, _deps())


def grade_handler(event, ctx):
    if event.get("skipped"):
        log.info("skip duplicate upload=%s", event["upload_id"])
        return {"user_sub": event["user_sub"], "upload_id": event["upload_id"], "status": "skipped"}
    log.info("grade upload=%s", event["upload_id"])
    run_grade(event["user_sub"], event["upload_id"], event.get("card_id"), _deps())
    return {"user_sub": event["user_sub"], "upload_id": event["upload_id"], "status": "ready"}


def refresh_prices_handler(event, ctx):
    """Scheduled daily: record today's (UTC) market price for every catalog card. Logs counts only."""
    from datetime import UTC, datetime

    import httpx

    from pokemanager.prices.refresh import refresh_prices

    today = datetime.now(UTC).date().isoformat()
    with httpx.Client() as client:
        counts = refresh_prices(_deps().repos, client, today)
    log.info("refresh day=%s %s", today, counts)
    return {"day": today, **counts}


def refresh_front_page_handler(event, ctx):
    """Scheduled daily: news, drops and Boston card shops for the front page. Logs counts only."""
    import time

    import httpx

    from pokemanager.frontpage.refresh import refresh_front_page

    with httpx.Client() as client:
        counts = refresh_front_page(_deps().repos, client, int(time.time()))
    log.info("front page %s", counts)
    return counts


def _readable(cause: str) -> str:
    try:
        data = json.loads(cause)
        return f"{data.get('errorType', 'Error')}: {data.get('errorMessage', '')}".strip()
    except (TypeError, ValueError):
        return cause or "unknown error"


def fail_handler(event, ctx):
    """Input is the failed state's input plus `error` ({Error, Cause}). Identify's input is the raw S3 event."""
    if "user_sub" in event:
        user_sub, upload_id = event["user_sub"], event["upload_id"]
    else:
        user_sub, upload_id = parse_manifest_key(event["detail"]["object"]["key"])
    cause = _readable((event.get("error") or {}).get("Cause", ""))
    log.info("mark failed upload=%s", upload_id)
    run_fail(user_sub, upload_id, cause, _deps())
    return {"user_sub": user_sub, "upload_id": upload_id, "status": "failed"}
