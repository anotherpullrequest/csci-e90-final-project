"""Add-card flow: presigned uploads, status polling, confirm, catalog search."""
import time
from datetime import UTC, datetime
from uuid import uuid4

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse

from pokemanager.grading.math import worth_it
from pokemanager.models import InventoryItem, User
from pokemanager.pipeline.keys import photo_key
from pokemanager.web.auth import current_user

router = APIRouter()
MAX_PHOTO_BYTES = 10 * 1024 * 1024
MAX_MANIFEST_BYTES = 1024
UPLOAD_TTL = 300
PHOTO_TYPES = {"image/jpeg", "image/png"}
PROCESSING = {"uploaded", "identifying", "grading"}
STALE_AFTER_SECONDS = 360  # state machine timeout is 5 minutes
STALE_MESSAGE = "Processing took too long. Please try again."


def _render(request: Request, template: str, ctx: dict):
    return request.app.state.templates.TemplateResponse(request, template, ctx)


def _own_upload(deps, user: User, upload_id: str):
    upload = deps.repos.uploads.get(user.sub, upload_id)
    if upload is None:
        raise HTTPException(404, "not found")
    return upload


@router.get("/add")
def add_page(request: Request, user: User = Depends(current_user)):
    return _render(request, "add.html", {"user": user})


@router.post("/uploads")
async def create_upload(request: Request, user: User = Depends(current_user)):
    deps = request.app.state.deps
    body = {}
    if request.headers.get("content-type", "").startswith("application/json"):
        body = await request.json() or {}
    types = {"front.jpg": body.get("front", "image/jpeg"), "back.jpg": body.get("back", "image/jpeg")}
    if any(t not in PHOTO_TYPES for t in types.values()):
        raise HTTPException(400, "photos must be image/jpeg or image/png")
    upload_id = uuid4().hex
    deps.repos.uploads.create(user.sub, upload_id)
    posts = {}
    for name, (ctype, max_bytes) in {**{n: (t, MAX_PHOTO_BYTES) for n, t in types.items()},
                                     "manifest.json": ("application/json", MAX_MANIFEST_BYTES)}.items():
        posts[name] = deps.s3.generate_presigned_post(
            Bucket=deps.settings.photos_bucket, Key=photo_key(user.sub, upload_id, name),
            Fields={"Content-Type": ctype},
            Conditions=[["content-length-range", 1, max_bytes], {"Content-Type": ctype}],
            ExpiresIn=UPLOAD_TTL)
    return {"upload_id": upload_id, "posts": posts}


def _status_ctx(deps, upload, next_: str) -> dict:
    """Template context for the status fragment. `next_ == "live"` keeps polling and Confirm on the Live page."""
    best = deps.repos.catalog.get(upload.best_card_id) if upload.best_card_id else None
    alternatives = [c for c in (deps.repos.catalog.get(i) for i in upload.alternative_ids) if c]
    return {"upload": upload, "processing": upload.status in PROCESSING, "best": best, "alternatives": alternatives,
            "next": next_}


@router.get("/uploads/{upload_id}/status")
def upload_status(upload_id: str, request: Request, next: str = "", user: User = Depends(current_user)):
    deps = request.app.state.deps
    upload = _own_upload(deps, user, upload_id)
    if upload.status in PROCESSING and upload.created_at and time.time() - upload.created_at > STALE_AFTER_SECONDS:
        deps.repos.uploads.set_status(user.sub, upload_id, "failed", error=STALE_MESSAGE, unless=("confirmed", "ready"))
        upload = _own_upload(deps, user, upload_id)
    return _render(request, "upload_status.html", _status_ctx(deps, upload, next))


@router.post("/uploads/{upload_id}/confirm")
def confirm(upload_id: str, request: Request, card_id: str = Form(...), next: str = Form(""),
            user: User = Depends(current_user)):
    deps = request.app.state.deps
    upload = _own_upload(deps, user, upload_id)
    if upload.status not in ("ready", "failed"):
        raise HTTPException(409, f"upload is {upload.status}")
    if deps.repos.catalog.get(card_id) is None:
        raise HTTPException(400, "unknown card")
    deps.repos.inventory.add(InventoryItem(
        user.sub, upload_id, card_id, photo_key(user.sub, upload_id, "front.jpg"),
        photo_key(user.sub, upload_id, "back.jpg"), datetime.now(UTC).isoformat(timespec="seconds")))
    graded = deps.repos.grading.get(user.sub, upload_id)
    if graded and card_id != upload.best_card_id:
        est, _ = graded
        prices = deps.repos.prices.get(card_id)
        s = deps.settings
        deps.repos.grading.put(user.sub, upload_id, est,
                               worth_it(est, prices, s.grading_fee_cents, s.shipping_cents) if prices else None)
    deps.repos.uploads.set_status(user.sub, upload_id, "confirmed")
    if next == "live":  # stay on the Live page; the fragment links to the card
        return _render(request, "upload_status.html", _status_ctx(deps, _own_upload(deps, user, upload_id), "live"))
    return RedirectResponse(f"/cards/{upload_id}", status_code=303)


@router.get("/catalog/search")
def catalog_search(request: Request, q: str = "", upload_id: str = "", next: str = "",
                   user: User = Depends(current_user)):
    cards = request.app.state.deps.repos.catalog.search(q, limit=10)
    return _render(request, "search_results.html", {"cards": cards, "upload_id": upload_id, "q": q, "next": next})
