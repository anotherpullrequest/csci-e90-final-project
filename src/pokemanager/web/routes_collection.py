"""Collection page and (Task 13) the card / grade page."""
from fastapi import APIRouter, Depends, HTTPException, Request

from pokemanager.models import User
from pokemanager.portfolio import set_progress
from pokemanager.web.auth import current_user, optional_user

router = APIRouter()
PHOTO_URL_TTL = 3600
VARIANT_LABELS = {"holofoil": "Holofoil", "normal": "Normal", "reverse-holofoil": "Reverse holo"}


def photo_url(deps, key: str | None, fallback: str | None = None) -> str | None:
    if not key:
        return fallback
    return deps.s3.generate_presigned_url("get_object", Params={"Bucket": deps.settings.photos_bucket, "Key": key},
                                          ExpiresIn=PHOTO_URL_TTL)


@router.get("/")
def collection(request: Request, user: User | None = Depends(optional_user)):
    """Public landing page when signed out; the user's collection when signed in."""
    if user is None:
        return request.app.state.templates.TemplateResponse(request, "landing.html", {"user": None})
    deps = request.app.state.deps
    items = deps.repos.inventory.list(user.sub)
    cards = {c.card_id: c for c in deps.repos.catalog.all_cards()} if items else {}
    prices = deps.repos.prices.get_many({i.card_id for i in items}) if items else {}
    rows, total = [], 0
    for item in items:
        card, p = cards.get(item.card_id), prices.get(item.card_id)
        raw = p.raw_cents if p else None
        total += raw or 0
        rows.append({"item": item, "card": card, "raw_cents": raw,
                     "image": photo_url(deps, item.front_key, card.image_url if card else None)})
    return request.app.state.templates.TemplateResponse(request, "collection.html", {
        "user": user, "rows": rows, "total_cents": total, "progress": set_progress(items, list(cards.values()))})


@router.get("/cards/{item_id}")
def card_page(item_id: str, request: Request, user: User = Depends(current_user)):
    deps = request.app.state.deps
    item = deps.repos.inventory.get(user.sub, item_id)
    if item is None:
        raise HTTPException(404, "not found")
    card = deps.repos.catalog.get(item.card_id)
    prices = deps.repos.prices.get(item.card_id)
    history = deps.repos.price_history.get(item.card_id)
    graded = deps.repos.grading.get(user.sub, item_id)
    est, result = graded if graded else (None, None)
    return request.app.state.templates.TemplateResponse(request, "card.html", {
        "user": user, "item": item, "card": card, "prices": prices, "est": est, "result": result,
        "variant": VARIANT_LABELS.get(history.variant, history.variant) if history and history.variant else None,
        "front": photo_url(deps, item.front_key, card.image_url if card else None),
        "back": photo_url(deps, item.back_key)})
