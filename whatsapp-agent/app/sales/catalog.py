"""Catalog helpers: render a product as a grounded knowledge chunk + the fetch filter.

Products are searched through the shared ``knowledge_fetch`` (one retrieval path).
A product's chunk content is built ONLY from real catalog fields, so any pitch
grounded in it cannot invent features or prices.

Phase: 5.
"""

from __future__ import annotations

from typing import Any

# Filter passed to knowledge_fetch so only ACTIVE product chunks are searched.
PRODUCT_FILTER = {"kind": "product", "is_active": True}


def _get(product: Any, key: str, default=None):
    if isinstance(product, dict):
        return product.get(key, default)
    return getattr(product, key, default)


def product_text(product: Any) -> str:
    """Deterministic, real-catalog-only text for a product (the grounded chunk)."""
    parts = [str(_get(product, "name") or "")]
    description = _get(product, "description")
    if description:
        parts.append(str(description))
    features = _get(product, "features") or []
    if features:
        parts.append("Features: " + ", ".join(str(f) for f in features))
    price = _get(product, "price")
    if price is not None:
        parts.append(f"Price: {_get(product, 'currency') or ''}{price}".strip())
    return ". ".join(p for p in parts if p)


def product_metadata(product: Any) -> dict:
    price = _get(product, "price")
    return {
        "kind": "product",
        "product_id": str(_get(product, "id")),
        "is_active": bool(_get(product, "is_active", True)),
        "price": str(price) if price is not None else None,
        "currency": _get(product, "currency"),
    }


def index_product(store: Any, *, product: Any, embedding: list[float]) -> None:
    """Add a product to a KnowledgeStore as a grounded chunk (active or inactive)."""
    store.add(
        org_id=_get(product, "org_id"),
        content=product_text(product),
        embedding=embedding,
        title=_get(product, "name"),
        source="catalog",
        source_uri=_get(product, "sku"),
        metadata=product_metadata(product),
    )
