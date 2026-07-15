"""Per-vertical scenario packs — opt-in bundles of sequences + Smart Triggers that
wire the voice<->WhatsApp playbook for a vertical. Enabling a pack seeds its
sequences and its (enabled) automations into the org; it's idempotent.

Packs are plain data so they're easy to read, test, and extend. The voice pieces use
the Phase-7 triggers/actions (call_completed / voice_intent / whatsapp_intent and
place_call / start_sequence), with ``match`` filters so a rule fires only on the right
event shape (e.g. a *booked* call confirms; a *no-answer* call doesn't).
"""

from __future__ import annotations

from dataclasses import dataclass, field

from app.automation.engine import Automation


@dataclass(slots=True)
class Pack:
    key: str
    name: str
    vertical: str
    description: str
    sequences: list[dict] = field(default_factory=list)    # {key, name, steps:[{offset_hours, text, anchor?}]}
    automations: list[dict] = field(default_factory=list)  # {name, when, then, params, match}


PACKS: dict[str, Pack] = {
    "hospital": Pack(
        key="hospital", vertical="healthcare",
        name="Hospital — appointment confirm & reminders",
        description="When a call books an appointment, send a WhatsApp confirmation now plus "
                    "reminders 24h and 2h before the appointment time.",
        sequences=[{
            "key": "appt_confirm_reminders", "name": "Appointment confirm + reminders",
            "steps": [
                {"offset_hours": 0, "text": "✅ Your appointment is confirmed. We've sent the details here on WhatsApp."},
                {"offset_hours": -24, "anchor": "appointment", "text": "Reminder: your appointment is tomorrow. Reply RESCHEDULE if you need a new time."},
                {"offset_hours": -2, "anchor": "appointment", "text": "Reminder: your appointment is in 2 hours. See you soon!"},
            ],
        }],
        automations=[{
            "name": "Confirm + remind booked appointments", "when": "call_completed",
            "then": "start_sequence", "params": {"sequence_key": "appt_confirm_reminders"},
            "match": {"disposition": "appointment_booked"},
        }, {
            # A booking-grade WhatsApp message -> the AI calls back shortly after
            # to confirm by voice (purpose-led opening on the telecaller side).
            "name": "Confirm bookings with a follow-up call", "when": "whatsapp_intent",
            "then": "place_call",
            "params": {"purpose": "appointment_confirm", "delay_seconds": 60},
            "match": {"intent": "buy_intent"},
        }, {
            # The caller cancelled on the phone -> stop the confirm/reminder drip.
            "name": "Stop reminders on cancellation", "when": "call_completed",
            "then": "stop_sequence", "params": {},
            "match": {"disposition": "appointment_cancelled"},
        }],
    ),
    "sales": Pack(
        key="sales", vertical="sales",
        name="Sales — demo call & WhatsApp recap",
        description="Place a call when a demo intent is detected, then send a WhatsApp recap "
                    "sequence after a demo-requested call.",
        sequences=[{
            "key": "demo_recap", "name": "Demo recap + follow-up",
            "steps": [
                {"offset_hours": 0, "text": "Thanks for your time! Here's a recap of the demo and next steps."},
                {"offset_hours": 24, "text": "Following up on the demo — happy to answer any questions or get you started."},
            ],
        }],
        automations=[
            {"name": "Call on demo intent", "when": "voice_intent", "then": "place_call",
             "params": {"purpose": "sales_demo"}, "match": {"intent": "demo"}},
            {"name": "WhatsApp recap after demo call", "when": "call_completed",
             "then": "start_sequence", "params": {"sequence_key": "demo_recap"},
             "match": {"disposition": "demo_requested"}},
        ],
    ),
    "education": Pack(
        key="education", vertical="education",
        name="Education — enquiry call & brochure",
        description="Call a new enquiry, then send the brochure on WhatsApp after the call.",
        sequences=[{
            "key": "edu_brochure", "name": "Brochure + follow-up",
            "steps": [
                {"offset_hours": 0, "text": "Thanks for your enquiry! Here's our programme brochure and fee details."},
                {"offset_hours": 48, "text": "Any questions about the programme or admissions? We're here to help."},
            ],
        }],
        automations=[
            {"name": "Call new education enquiries", "when": "new_lead", "then": "place_call",
             "params": {"purpose": "education_enquiry"}},
            {"name": "Send brochure after enquiry call", "when": "call_completed",
             "then": "start_sequence", "params": {"sequence_key": "edu_brochure"},
             "match": {"disposition": "enquiry"}},
        ],
    ),
    "outbound": Pack(
        key="outbound", vertical="sales",
        name="Outbound — call imported leads & nurture",
        description="Every newly imported (or added) lead gets a voice call; after the "
                    "call, a WhatsApp nurture sequence keeps the conversation going.",
        sequences=[{
            "key": "csv_nurture", "name": "New-lead nurture",
            "steps": [
                {"offset_hours": 0, "text": "Great speaking with you! Here's a quick summary and how to get started."},
                {"offset_hours": 48, "text": "Just checking in — happy to help with any questions whenever you're ready."},
            ],
        }],
        automations=[
            {"name": "Call newly imported leads", "when": "new_lead", "then": "place_call",
             "params": {"purpose": "nurture"}},
            {"name": "Nurture after the call", "when": "call_completed",
             "then": "start_sequence", "params": {"sequence_key": "csv_nurture"}},
        ],
    ),
    "existing_upsell": Pack(
        key="existing_upsell", vertical="generic",
        name="Existing customers — renewal & upsell",
        description="When a known customer messages, skip the basics and start a renewal/"
                    "upsell sequence instead of re-qualifying them.",
        sequences=[{
            "key": "renewal_upsell", "name": "Renewal & upsell",
            "steps": [
                {"offset_hours": 0, "text": "Great to hear from you again! Based on your history, here's an offer we think you'll like."},
                {"offset_hours": 72, "text": "Just following up on that — want me to set it up for you?"},
            ],
        }],
        automations=[{
            "name": "Upsell existing customers", "when": "whatsapp_intent",
            "then": "start_sequence", "params": {"sequence_key": "renewal_upsell"},
            "match": {"is_existing": True}},
        ],
    ),
    "generic": Pack(
        key="generic", vertical="generic",
        name="Generic — talk-to-support callback",
        description="When someone asks to talk to support on WhatsApp, request a voice callback.",
        sequences=[],
        automations=[{
            "name": "Callback on support request", "when": "whatsapp_intent",
            "then": "request_callback", "params": {}, "match": {"intent": "support"}},
        ],
    ),
}


def _pack_aid(org_id: str, pack_key: str, i: int) -> str:
    return f"pack-{org_id}-{pack_key}-{i}"


def is_enabled(store, org_id: str, pack: Pack) -> bool:
    return store.get(_pack_aid(org_id, pack.key, 0)) is not None


def apply_pack(repo, store, org_id: str, pack: Pack) -> dict:
    """Seed the pack's sequences + automations for ``org_id``. Idempotent: existing
    sequence keys and already-seeded automations are left untouched."""
    existing = {s["key"] for s in repo.list_sequences(org_id=org_id)}
    seqs_created = 0
    for seq in pack.sequences:
        if seq["key"] not in existing:
            repo.create_sequence(
                {"key": seq["key"], "name": seq["name"], "vertical": pack.vertical, "steps": seq["steps"]},
                org_id=org_id)
            seqs_created += 1

    autos_created = 0
    for i, au in enumerate(pack.automations):
        aid = _pack_aid(org_id, pack.key, i)
        if store.get(aid) is None:
            store.add(Automation(id=aid, org_id=org_id, name=au["name"], when=au["when"],
                                 then=au["then"], params=au.get("params", {}),
                                 match=au.get("match", {})))
            autos_created += 1

    return {"pack": pack.key, "sequences_created": seqs_created, "automations_created": autos_created,
            "enabled": True}
