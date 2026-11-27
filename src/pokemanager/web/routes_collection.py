"""Collection page and (Task 13) the card / grade page."""
from fastapi import APIRouter, Depends, HTTPException, Request

from pokemanager.models import User
from pokemanager.web.auth import current_user

router = APIRouter()
PHOTO_URL_TTL = 3600


def photo_url(deps, key: str | None, fallback: str | None = None) -> str | None:
    if not key:
        return fallback
    return deps.s3.generate_presigned_url("get_object", Params={"Bucket": deps.settings.photos_bucket, "Key": key},
                                          ExpiresIn=PHOTO_URL_TTL)


@router.get("/")
def collection(request: Request, user: User = Depends(current_user)):
    deps = request.app.state.deps
    rows, total = [], 0
    for item in deps.repos.inventory.list(user.sub):
        card = deps.repos.catalog.get(item.card_id)
        prices = deps.repos.prices.get(item.card_id)
        raw = prices.raw_cents if prices else None
        total += raw or 0
        rows.append({"item": item, "card": card, "raw_cents": raw,
                     "image": photo_url(deps, item.front_key, card.image_url if card else None)})
    return request.app.state.templates.TemplateResponse(
        request, "collection.html", {"user": user, "rows": rows, "total_cents": total})


@router.get("/cards/{item_id}")
def card_page(item_id: str, request: Request, user: User = Depends(current_user)):
    deps = request.app.state.deps
    item = deps.repos.inventory.get(user.sub, item_id)
    if item is None:
        raise HTTPException(404, "not found")
    card = deps.repos.catalog.get(item.card_id)
    prices = deps.repos.prices.get(item.card_id)
    graded = deps.repos.grading.get(user.sub, item_id)
    est, result = graded if graded else (None, None)
    return request.app.state.templates.TemplateResponse(request, "card.html", {
        "user": user, "item": item, "card": card, "prices": prices, "est": est, "result": result,
        "front": photo_url(deps, item.front_key, card.image_url if card else None),
        "back": photo_url(deps, item.back_key)})
