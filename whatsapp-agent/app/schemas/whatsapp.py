"""Parsers for inbound WhatsApp Cloud API webhook payloads.

Pure functions that flatten Meta's nested entry/changes/value structure into simple
dicts — inbound messages and delivery/read/failed status callbacks.

Phase: 5 (Stage 0B).
"""

from __future__ import annotations

from typing import Iterator


def iter_inbound_messages(body: dict) -> Iterator[dict]:
    """Customer-sent inbound messages only.

    Gated on ``change.field == "messages"`` so Coexistence traffic (business-app
    echoes on ``smb_message_echoes``, ``history`` sync, ``smb_app_state_sync``) is
    NEVER mistaken for a customer message the AI should answer. Payloads without a
    ``field`` (older shapes / tests) are still treated as messages.
    """
    for entry in body.get("entry", []):
        for change in entry.get("changes", []):
            field = change.get("field")
            if field is not None and field != "messages":
                continue
            value = change.get("value", {})
            phone_number_id = value.get("metadata", {}).get("phone_number_id")
            names = {
                c.get("wa_id"): (c.get("profile") or {}).get("name")
                for c in value.get("contacts", [])
            }
            for m in value.get("messages", []):
                yield {
                    "phone_number_id": phone_number_id,
                    "from": m.get("from"),
                    "id": m.get("id"),
                    "type": m.get("type"),
                    "text": (m.get("text") or {}).get("body"),
                    "name": names.get(m.get("from")),
                    "timestamp": m.get("timestamp"),
                }


def iter_message_echoes(body: dict) -> Iterator[dict]:
    """Coexistence echoes — messages the business sent from the WhatsApp Business app.

    Arrive under ``field == "smb_message_echoes"`` with ``value.message_echoes[]``.
    ``to`` is the customer (the conversation key); ``from`` is the business number.
    An echo means a human is handling the chat from the app, so the AI must stand down.
    """
    for entry in body.get("entry", []):
        for change in entry.get("changes", []):
            if change.get("field") not in ("smb_message_echoes", "message_echoes"):
                continue
            value = change.get("value", {})
            phone_number_id = value.get("metadata", {}).get("phone_number_id")
            for m in value.get("message_echoes", []):
                yield {
                    "phone_number_id": phone_number_id,
                    "to": m.get("to"),        # the customer the business messaged
                    "from": m.get("from"),    # the business number
                    "id": m.get("id"),
                    "type": m.get("type"),
                    "text": (m.get("text") or {}).get("body"),
                    "timestamp": m.get("timestamp"),
                }


def iter_statuses(body: dict) -> Iterator[dict]:
    for entry in body.get("entry", []):
        for change in entry.get("changes", []):
            # Delivery/read/failed callbacks ride the 'messages' field; gate like
            # iter_inbound_messages so coexistence/other fields can't inject statuses.
            field = change.get("field")
            if field is not None and field != "messages":
                continue
            value = change.get("value", {})
            phone_number_id = value.get("metadata", {}).get("phone_number_id")
            for s in value.get("statuses", []):
                yield {
                    "id": s.get("id"),
                    "status": s.get("status"),
                    "recipient": s.get("recipient_id"),
                    "phone_number_id": phone_number_id,
                }
