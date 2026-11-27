"""Pipeline steps run by the Step Functions Lambdas. Plain functions over injected dependencies."""
from dataclasses import dataclass
from types import SimpleNamespace
from typing import Any

from pokemanager.catalog.match import match_card
from pokemanager.config import Settings
from pokemanager.grading.guide import retrieve_guide
from pokemanager.grading.math import worth_it
from pokemanager.pipeline.keys import photo_key
from pokemanager.vision.grade import grade_card
from pokemanager.vision.identify import identify_card
from pokemanager.vision.images import prepare_image

GUIDE_QUERY = "centering corners edges surface standards"
MAX_ERROR_CHARS = 300


@dataclass
class Deps:
    settings: Settings
    s3: Any
    bedrock: Any
    kb: Any
    repos: SimpleNamespace

    @classmethod
    def from_env(cls) -> "Deps":
        import boto3

        from pokemanager.repos.tables import build_repos

        s = Settings.from_env()
        names = {"catalog": s.table_catalog, "prices": s.table_prices, "uploads": s.table_uploads,
                 "inventory": s.table_inventory, "grading": s.table_grading, "sessions": s.table_sessions}
        return cls(
            settings=s,
            s3=boto3.client("s3", region_name=s.region),
            bedrock=boto3.client("bedrock-runtime", region_name=s.region),
            kb=boto3.client("bedrock-agent-runtime", region_name=s.region) if s.kb_id else None,
            repos=build_repos(boto3.resource("dynamodb", region_name=s.region), names),
        )


def _read_photo(deps: Deps, user_sub: str, upload_id: str, name: str) -> bytes:
    obj = deps.s3.get_object(Bucket=deps.settings.photos_bucket, Key=photo_key(user_sub, upload_id, name))
    return prepare_image(obj["Body"].read())


def run_identify(user_sub: str, upload_id: str, deps: Deps) -> dict:
    deps.repos.uploads.set_status(user_sub, upload_id, "identifying")
    front = _read_photo(deps, user_sub, upload_id, "front.jpg")
    ident = identify_card(front, deps.bedrock, deps.settings.bedrock_model_id)
    match = match_card(ident, deps.repos.catalog)
    best_id = match.best.card_id if match.best else None
    deps.repos.uploads.save_identify(user_sub, upload_id, ident, best_id, [c.card_id for c in match.alternatives])
    deps.repos.uploads.set_status(user_sub, upload_id, "grading")
    return {"user_sub": user_sub, "upload_id": upload_id, "card_id": best_id}


def run_grade(user_sub: str, upload_id: str, card_id: str | None, deps: Deps) -> None:
    front = _read_photo(deps, user_sub, upload_id, "front.jpg")
    back = _read_photo(deps, user_sub, upload_id, "back.jpg")
    guide = retrieve_guide(GUIDE_QUERY, deps.kb, deps.settings.kb_id)
    est = grade_card(front, back, guide, deps.bedrock, deps.settings.bedrock_model_id)
    prices = deps.repos.prices.get(card_id) if card_id else None
    result = worth_it(est, prices, deps.settings.grading_fee_cents, deps.settings.shipping_cents) if prices else None
    deps.repos.grading.put(user_sub, upload_id, est, result)
    deps.repos.uploads.set_status(user_sub, upload_id, "ready")


def run_fail(user_sub: str, upload_id: str, cause: str, deps: Deps) -> None:
    deps.repos.uploads.set_status(user_sub, upload_id, "failed", error=(cause or "unknown error")[:MAX_ERROR_CHARS])
