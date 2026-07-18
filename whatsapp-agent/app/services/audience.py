"""Audience categories — first-class grouping of WhatsApp end-users.

The console groups contacts by where they are in the hospital patient journey so
sequences (drip follow-ups) and broadcasts can target a *category* instead of a
hand-built JSON filter. This module is the single source of truth for the
category vocabulary and the one reusable ``resolve_audience`` primitive both
features share.

Categories are stored on ``Contact.category`` (a first-class column, backfilled
from ``attributes.category`` for rows created before the column existed). Keep the
keys stable — sequences and broadcasts persist them.

Phase: audience foundation.
"""

from __future__ import annotations

from typing import Any

from app.services.consent import is_contactable

# --- category vocabulary ----------------------------------------------------
# Ordered roughly along the patient lifecycle. `key` is the stable machine value
# persisted on contacts / sequences / broadcasts; `label` + `description` are for
# the console UI.
CATEGORIES: list[dict[str, str]] = [
    {"key": "new_enquiry", "label": "New enquiry",
     "description": "First contact — has enquired but not yet booked."},
    {"key": "awaiting_appointment", "label": "Awaiting appointment",
     "description": "Appointment booked or being scheduled; not yet seen."},
    {"key": "post_appointment", "label": "Post-appointment follow-up",
     "description": "Seen a doctor recently — reports, recovery, feedback."},
    {"key": "returning_patient", "label": "Returning patient",
     "description": "Existing patient with prior visit history."},
    {"key": "vip", "label": "VIP / priority",
     "description": "High-value or priority patients handled first."},
    {"key": "dormant", "label": "Dormant",
     "description": "No activity for a long time — re-engagement candidates."},
]

CATEGORY_KEYS: set[str] = {c["key"] for c in CATEGORIES}
DEFAULT_CATEGORY = "new_enquiry"


def is_valid_category(key: str | None) -> bool:
    return key in CATEGORY_KEYS


def category_label(key: str | None) -> str | None:
    for c in CATEGORIES:
        if c["key"] == key:
            return c["label"]
    return None


def contact_category(contact: Any) -> str | None:
    """Read a contact's category from the column, falling back to attributes.

    Works for both ORM rows (``Contact``) and the in-memory mock dicts.
    """
    if isinstance(contact, dict):
        return contact.get("category") or (contact.get("attributes") or {}).get("category")
    cat = getattr(contact, "category", None)
    if cat:
        return cat
    attrs = getattr(contact, "attributes", None) or {}
    return attrs.get("category")


# --- the shared segmentation primitive --------------------------------------


def resolve_audience(
    contacts: list[Any], *, category: str | None = None,
    vertical: str | None = None, attributes: dict | None = None,
) -> list[Any]:
    """Opted-in, not-unsubscribed contacts matching the filter (scrubs opt-outs/DND).

    A superset of the broadcaster's original ``segment_audience`` — it adds the
    first-class ``category`` filter so sequences and broadcasts share one resolver.
    All supplied criteria are AND-ed together.
    """
    out = []
    for contact in contacts:
        if not is_contactable(contact):  # excludes opt-out + DND (which set unsubscribed)
            continue
        if category and contact_category(contact) != category:
            continue
        if vertical and getattr(contact, "vertical", None) != vertical:
            continue
        if attributes:
            cattrs = getattr(contact, "attributes", None) or {}
            if not all(cattrs.get(k) == v for k, v in attributes.items()):
                continue
        out.append(contact)
    return out
