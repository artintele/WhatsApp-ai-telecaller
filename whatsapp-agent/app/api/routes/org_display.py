"""Public org display page + operator-auth editor.

``public_router`` serves the sanitized page at ``/p/{slug}`` (no auth; rate-limited by
the protection middleware). ``editor_router`` (operator-auth, mounted under /api) lets
an org set its page markdown. Only the org's own page is editable; no secrets are
exposed — the public page is rendered markdown and nothing else.

Phase: 5.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import HTMLResponse

from app.api.deps import get_org_page_store, require_operator
from app.api.schemas import OperatorOut, OrgPageIn, OrgPageOut

public_router = APIRouter(tags=["org-display"])
editor_router = APIRouter(tags=["org-display"])


@public_router.get("/p/{slug}", response_class=HTMLResponse)
def public_page(slug: str, store=Depends(get_org_page_store)):
    html_page = store.rendered(slug)
    if html_page is None:
        raise HTTPException(status_code=404, detail="page not found")
    return HTMLResponse(html_page)


@editor_router.get("/org-page", response_model=OrgPageOut)
def get_org_page(operator: OperatorOut = Depends(require_operator), store=Depends(get_org_page_store)):
    page = store.get_by_org(operator.org_id)
    if page is None:
        raise HTTPException(status_code=404, detail="no page for org")
    return page


@editor_router.put("/org-page", response_model=OrgPageOut)
def put_org_page(body: OrgPageIn, operator: OperatorOut = Depends(require_operator),
                 store=Depends(get_org_page_store)):
    existing = store.get_by_slug(body.slug)
    if existing and existing["org_id"] != operator.org_id:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="slug already taken")
    return store.upsert(
        org_id=operator.org_id, slug=body.slug, title=body.title,
        markdown=body.markdown, is_published=body.is_published,
    )
