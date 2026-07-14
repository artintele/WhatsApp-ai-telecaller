"""Org page storage + render cache.

One published markdown page per org, addressable by a public slug. Rendered HTML is
cached per slug and invalidated on edit. Production swaps a DB-backed store (org_pages).

Phase: 5.
"""

from __future__ import annotations


from app.display.markdown import render_markdown, render_page
from app.utils.time_windows import utcnow


class InMemoryOrgPageStore:
    def __init__(self) -> None:
        self._by_slug: dict[str, dict] = {}
        self._slug_for_org: dict[str, str] = {}
        self._cache: dict[str, str] = {}

    def upsert(self, *, org_id: str, slug: str, title: str, markdown: str,
               is_published: bool = True) -> dict:
        previous = self._slug_for_org.get(org_id)
        if previous and previous != slug:
            self._by_slug.pop(previous, None)
            self._cache.pop(previous, None)
        page = {"org_id": org_id, "slug": slug, "title": title, "markdown": markdown,
                "is_published": is_published, "updated_at": utcnow()}
        self._by_slug[slug] = page
        self._slug_for_org[org_id] = slug
        self._cache.pop(slug, None)  # invalidate render cache
        return page

    def get_by_slug(self, slug: str) -> dict | None:
        return self._by_slug.get(slug)

    def get_by_org(self, org_id: str) -> dict | None:
        slug = self._slug_for_org.get(org_id)
        return self._by_slug.get(slug) if slug else None

    def rendered(self, slug: str) -> str | None:
        """Full sanitized HTML page for a published slug, cached."""
        if slug in self._cache:
            return self._cache[slug]
        page = self._by_slug.get(slug)
        if not page or not page.get("is_published"):
            return None
        html_page = render_page(page["title"], render_markdown(page["markdown"]))
        self._cache[slug] = html_page
        return html_page
