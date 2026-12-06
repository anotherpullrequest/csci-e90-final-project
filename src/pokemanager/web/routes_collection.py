"""Collection page and (Task 13) the card / grade page."""
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import RedirectResponse

from pokemanager.models import User
from pokemanager.web.collection_view import collection_view, filter_options, scope_items
from pokemanager.web.auth import current_user, optional_user

router = APIRouter()
PHOTO_URL_TTL = 3600
VARIANT_LABELS = {"holofoil": "Holofoil", "normal": "Normal", "reverse-holofoil": "Reverse holo"}


def photo_url(deps, key: str | None, fallback: str | None = None) -> str | None:
    if not key:
        return fallback
    return deps.s3.generate_presigned_url("get_object", Params={"Bucket": deps.settings.photos_bucket, "Key": key},
                                          ExpiresIn=PHOTO_URL_TTL)


def tile_image(url: str | None) -> str | None:
    """Grid tiles use TCGdex's small WebP (~20 KB) instead of the full-size PNG (~400 KB); the card page keeps high."""
    return url[: -len("/high.png")] + "/low.webp" if url and url.endswith("/high.png") else url


@router.get("/")
def collection(request: Request, user: User | None = Depends(optional_user),
               filter_: str = Query("", alias="filter"), set_: str = Query("", alias="set"), series: str = "",
               missing: str = "", sort: str = ""):
    """Public landing page when signed out; the user's collection when signed in.

    Filters: `filter=set:<id>|series:<id>` (from the select) or plain `set=` / `series=`; `missing=1`;
    `sort=number|value|rarity` orders the tiles inside each set."""
    if user is None:
        from pokemanager.web.routes_home import render_home
        return render_home(request, None)
    if user.role == "admin":
        return RedirectResponse("/admin", status_code=303)
    kind, _, value = filter_.partition(":")
    set_id = value if kind == "set" else set_
    series_id = value if kind == "series" else series
    deps = request.app.state.deps
    items = deps.repos.inventory.list(user.sub)
    cards = deps.repos.catalog.all_cards() if items else []
    prices = deps.repos.prices.get_many({i.card_id for i in items}) if items else {}
    view = collection_view(items, cards, prices, set_id or None, series_id or None, missing == "1", sort or "number")
    for group in view["groups"]:
        for s in group["sets"]:
            for t in s["tiles"]:
                fallback = tile_image(t["card"].image_url) if t["card"] else None
                t["image"] = photo_url(deps, t["item"].front_key, fallback) if t["item"] else fallback
    if view["show_missing"]:
        from pokemanager.web.routes_market import cheapest_by_card
        for_sale = cheapest_by_card(deps.repos)
        for group in view["groups"]:
            for s in group["sets"]:
                for t in s["tiles"]:
                    if t["missing"] and t["card"]:
                        t["for_sale_cents"] = for_sale.get(t["card"].card_id)
    total = sum(p.raw_cents for i in items if (p := prices.get(i.card_id)))
    selected = (f"set:{view['selected_set']}" if view["selected_set"]
                else f"series:{view['selected_series']}" if view["selected_series"] else "")
    scoped, scope = scope_items(items, {c.card_id: c for c in cards}, selected)
    chart_total = sum(p.raw_cents for i in scoped if (p := prices.get(i.card_id)))
    return request.app.state.templates.TemplateResponse(request, "collection.html", {
        "user": user, "has_items": bool(items), "total_cents": total, "view": view,
        "options": filter_options(cards, items), "selected": selected,
        "chart_total": chart_total, "chart_scope": scope})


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
