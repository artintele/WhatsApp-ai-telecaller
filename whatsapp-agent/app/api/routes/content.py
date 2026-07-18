"""Content library: reusable follow-up media (reels, brochures, images, links).

Reads are operator-auth; create/delete/import are admin-only (server also enforces).
Instagram import uses the Graph API Business Discovery source when a token is
configured, else a MOCK source with sample reels.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from app.api.deps import get_repo, require_admin, require_operator
from app.api.schemas import (
    ContentAssetOut,
    CreateContentRequest,
    ImportContentResult,
    ImportInstagramRequest,
    OperatorOut,
)
from app.core.config import get_settings
from app.integrations.instagram import build_instagram_source

router = APIRouter(tags=["content"])

VALID_KINDS = {"reel", "brochure", "image", "video", "link"}


@router.get("/content", response_model=list[ContentAssetOut])
def list_content(kind: str | None = None, tag: str | None = None, repo=Depends(get_repo),
                 operator: OperatorOut = Depends(require_operator)):
    return repo.list_content(org_id=operator.org_id, kind=kind, tag=tag)


@router.post("/content", response_model=ContentAssetOut, status_code=201)
def create_content(body: CreateContentRequest, repo=Depends(get_repo),
                   operator: OperatorOut = Depends(require_admin)):
    if body.kind not in VALID_KINDS:
        raise HTTPException(status_code=422, detail=f"unknown kind: {body.kind}")
    return repo.create_content(body.model_dump(), org_id=operator.org_id)


@router.delete("/content/{content_id}", status_code=204)
def delete_content(content_id: str, repo=Depends(get_repo),
                   operator: OperatorOut = Depends(require_admin)):
    if not repo.delete_content(content_id, org_id=operator.org_id):
        raise HTTPException(status_code=404, detail="content not found")


@router.post("/content/import/instagram", response_model=ImportContentResult)
async def import_instagram(body: ImportInstagramRequest, repo=Depends(get_repo),
                           operator: OperatorOut = Depends(require_admin)):
    """Pull the hospital's reels via the Instagram Graph API (or sample reels in MOCK)."""
    settings = get_settings()
    source = build_instagram_source(settings)
    handle = body.handle or settings.instagram_handle
    try:
        assets = await source.fetch_reels(handle, limit=body.limit)
    except Exception as exc:  # noqa: BLE001 — surface a clean error to the operator
        raise HTTPException(status_code=502, detail=f"instagram fetch failed: {exc}")
    result = repo.import_instagram_content(assets, org_id=operator.org_id)
    result["provider"] = source.__class__.__name__
    return result
