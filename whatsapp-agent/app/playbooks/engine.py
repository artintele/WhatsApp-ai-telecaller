"""Event-anchored, multi-party playbooks — the generalization of appointment reminders.

A **playbook** couples a trigger event (an appointment is booked, a report is
ready, a payment is due, …) to one or more **party tracks**. Each track targets a
role (patient / doctor / billing / caregiver / staff) and carries its own ordered,
timed steps. When the event fires, the playbook is *instantiated*: for every role
that has a resolved party (a WhatsApp identity), every step is scheduled — relative
to the event time, or counted back from an anchor such as the appointment time.

The human authors the playbook once (which parties, which messages, what timing);
this module deterministically expands it into concrete scheduled sends. Content
personalization and AI authoring live elsewhere — this layer is pure and testable.

Phase: playbooks foundation.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

# --- vocabulary -------------------------------------------------------------
# Trigger events a playbook can hang off. Keep keys stable — they are persisted.
EVENTS: list[dict[str, str]] = [
    {"key": "appointment_booked", "label": "An appointment is booked"},
    {"key": "appointment_rescheduled", "label": "An appointment is rescheduled"},
    {"key": "appointment_cancelled", "label": "An appointment is cancelled"},
    {"key": "ad_enquiry", "label": "A lead enquires from an ad (Instagram/Meta)"},
    {"key": "report_ready", "label": "A lab/diagnostic report is ready"},
    {"key": "payment_due", "label": "A payment is due"},
    {"key": "discharge", "label": "A patient is discharged"},
    {"key": "no_show", "label": "A patient misses an appointment"},
]

# Parties a track can address.
ROLES: list[dict[str, str]] = [
    {"key": "patient", "label": "Patient"},
    {"key": "doctor", "label": "Doctor"},
    {"key": "caregiver", "label": "Caregiver / family"},
    {"key": "billing", "label": "Billing desk"},
    {"key": "staff", "label": "Front-desk / staff"},
]

EVENT_KEYS = {e["key"] for e in EVENTS}
ROLE_KEYS = {r["key"] for r in ROLES}


def event_label(key: str | None) -> str | None:
    return next((e["label"] for e in EVENTS if e["key"] == key), key)


def role_label(key: str | None) -> str | None:
    return next((r["label"] for r in ROLES if r["key"] == key), key)


def _step_send_at(step: dict, *, anchor_at: datetime | None, now: datetime) -> datetime:
    """When a step fires: offset_hours from the anchor when the step is anchored
    (e.g. -24 => 24h before the appointment), otherwise from ``now`` (the event)."""
    offset = timedelta(hours=float(step.get("offset_hours", 0)))
    base = anchor_at if (step.get("anchor") and anchor_at is not None) else now
    return base + offset


def instantiate_timeline(
    tracks: list[dict],
    *,
    parties: dict[str, dict],
    anchor_at: datetime | None,
    now: datetime,
) -> list[dict]:
    """Expand a playbook's party tracks into concrete scheduled sends.

    ``parties`` maps a role -> {label, wa_id, contact_id}. Only roles with a
    resolved party produce sends; a track for an unresolved role is skipped (so a
    playbook with a doctor track still works for a booking with no doctor set).
    Returns items sorted by send time.
    """
    timeline: list[dict] = []
    for track in tracks or []:
        role = track.get("role")
        party = parties.get(role)
        if not party or not party.get("wa_id"):
            continue
        for i, step in enumerate(track.get("steps") or []):
            timeline.append({
                "role": role,
                "party_label": party.get("label") or party.get("wa_id"),
                "wa_id": party.get("wa_id"),
                "contact_id": party.get("contact_id"),
                "step_index": i,
                "offset_hours": float(step.get("offset_hours", 0)),
                "anchored": bool(step.get("anchor")),
                "send_at": _step_send_at(step, anchor_at=anchor_at, now=now),
                "channel": step.get("channel", "whatsapp"),
                "template_name": step.get("template_name"),
                "template_language": step.get("template_language"),
                "text": step.get("text"),
                # Attached content (reel / brochure / image / link) for this step.
                "media": step.get("media") or None,
            })
    timeline.sort(key=lambda x: x["send_at"])
    return timeline
