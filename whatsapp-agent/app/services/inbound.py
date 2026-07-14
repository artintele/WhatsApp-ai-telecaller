"""Inbound WhatsApp processing: message → reply, status → quality.

Orchestrates the full inbound loop with injected collaborators (repo, BSP, reply
engine, protection, quality) so it's deterministic in tests and swappable in prod:

  message:  resolve org → upsert contact/conversation (org-scoped) → refresh 24h
            window → persist → protection screen → STOP handling → reply engine →
            send through the anti-ban gate → persist outbound.
  status:   update the message + feed delivered/read/failed into quality watch.

Phase: 5 (Stage 0B).
"""

from __future__ import annotations

import hashlib
import uuid
from typing import Any, Protocol, runtime_checkable

from app.antiban.gate import OutboundRequest, send_outbound
from app.antiban import quality_watch
from app.schemas.whatsapp import iter_inbound_messages, iter_message_echoes, iter_statuses
from app.services import consent as consent_service
from app.services.conversation_router import register_inbound
from app.utils.time_windows import utcnow


@runtime_checkable
class ReplyEngine(Protocol):
    async def answer(self, text: str, *, org_id: str, contact: Any, conversation: Any) -> Any: ...


class MockReplyEngine:
    """Canned grounded reply for MOCK mode (prod wraps the real RAG pipeline)."""

    async def answer(self, text: str, *, org_id: str, contact: Any, conversation: Any) -> Any:
        from dataclasses import dataclass

        @dataclass
        class _R:
            reply: str
            handoff: bool = False
            language: str = "en"
            escalate: bool = False

        return _R(reply="Thanks for your message — how can I help today?")


class InMemoryInboundRepo:
    """No-DB repo for dev/tests; prod swaps a session-backed implementation."""

    def __init__(self) -> None:
        self.contacts: dict[tuple[str, str], Any] = {}
        self.conversations: dict[str, Any] = {}
        self.messages: list[dict] = []
        self.consent_events: list[Any] = []
        self.numbers: dict[str, Any] = {}

    def upsert_contact(self, *, org_id: str, wa_id: str, name: str | None) -> Any:
        from app.db.models.contact import Contact

        existing = self.contacts.get((org_id, wa_id))
        if existing is not None:
            return existing
        contact = Contact(id=uuid.uuid4(), org_id=org_id, wa_id=wa_id, profile_name=name,
                          vertical="default", is_opted_in=False, is_unsubscribed=False, attributes={})
        self.contacts[(org_id, wa_id)] = contact
        return contact

    def get_or_create_conversation(self, *, org_id: str, contact: Any) -> Any:
        from app.db.models.conversation import Conversation

        conv = self.conversations.get(str(contact.id))
        if conv is None:
            conv = Conversation(id=uuid.uuid4(), org_id=org_id, contact_id=contact.id,
                                vertical=getattr(contact, "vertical", "default"), state="open",
                                ai_enabled=True)
            self.conversations[str(contact.id)] = conv
        return conv

    def add_message(self, *, conversation: Any, direction: str, text: str | None,
                    wa_message_id: str | None = None, status: str | None = None,
                    sent_by: str | None = None) -> dict:
        msg = {"id": str(uuid.uuid4()), "conversation_id": str(conversation.id),
               "direction": direction, "text": text, "wa_message_id": wa_message_id,
               "status": status, "sent_by": sent_by}
        self.messages.append(msg)
        return msg

    def add(self, instance: Any) -> None:  # consent-event sink
        self.consent_events.append(instance)

    def find_message(self, wa_message_id: str) -> dict | None:
        return next((m for m in self.messages if m.get("wa_message_id") == wa_message_id), None)

    def number_for(self, phone_number_id: str | None) -> Any | None:
        return self.numbers.get(phone_number_id) if phone_number_id else None


_STATUS_TO_QUALITY = {"delivered": "delivered", "read": "read", "failed": "failed"}


def _synthetic_echo_id(customer_wa: str, timestamp: Any, text: str | None) -> str:
    """Stable dedup key for a business-app echo that arrives without a message id."""
    digest = hashlib.sha1(f"{customer_wa}\x00{timestamp}\x00{text or ''}".encode()).hexdigest()[:16]
    return f"echo-syn:{digest}"


class InboundProcessor:
    def __init__(self, *, repo: Any, bsp: Any, reply_engine: ReplyEngine, org_resolver: Any,
                 protector: Any | None = None, quality_repo: Any | None = None,
                 pacer: Any | None = None, quality_watch_obj: Any | None = None,
                 idempotency: Any | None = None, control: Any | None = None,
                 app_takeover_ttl_seconds: int | None = None, logger: Any | None = None) -> None:
        self._repo = repo
        self._bsp = bsp
        self._reply = reply_engine
        self._org_resolver = org_resolver
        self._protector = protector
        self._quality_repo = quality_repo
        self._pacer = pacer
        self._quality = quality_watch_obj
        self._idempotency = idempotency
        self._control = control  # shared AI-pause state, single source of truth
        self._app_ttl = app_takeover_ttl_seconds  # auto-clear an app takeover after this
        self._logger = logger

    # --- idempotency: reserve-then-commit (release on failure so retries re-drive) ----
    def _reserve(self, wamid: str | None) -> bool:
        if not wamid or self._idempotency is None:
            return True
        return self._idempotency.reserve(wamid)

    def _commit(self, wamid: str | None) -> None:
        if wamid and self._idempotency is not None:
            self._idempotency.commit(wamid)

    def _release(self, wamid: str | None) -> None:
        if wamid and self._idempotency is not None:
            self._idempotency.release(wamid)

    def _ai_paused(self, conversation: Any, org_id: str, wa_id: str | None) -> bool:
        """The shared control is the single source of truth when present; without one
        (bare tests) fall back to the conversation's own mirror fields."""
        if self._control is not None:
            return not self._control.is_ai_enabled(org_id, wa_id)
        return not getattr(conversation, "ai_enabled", True) or conversation.state == "handoff"

    def _mark_handoff(self, conversation: Any, *, org_id: str, wa_id: str | None, by: str,
                      ttl_seconds: int | None = None, assigned_to: str | None = None) -> None:
        """Hand a conversation to a human. Control is authoritative; conversation fields
        are kept as mirrors so any direct reader still sees the handoff."""
        conversation.state = "handoff"
        conversation.ai_enabled = False
        if assigned_to is not None:
            conversation.assigned_to = assigned_to
        if self._control is not None:
            self._control.pause(org_id, wa_id, by=by, ttl_seconds=ttl_seconds)

    async def handle_echo(self, e: dict) -> dict:
        """Coexistence: the business owner replied from the WhatsApp Business app.

        Record it on the customer's timeline as human-sent and PAUSE the AI for that
        conversation, so the bot and the human never both answer — this is what lets the
        owner use the WhatsApp Business app and this app on the SAME number at once. The
        pause carries a TTL so a one-off app reply doesn't silence the AI forever.
        """
        customer_wa = e.get("to")
        if not customer_wa:
            return {"action": "echo_ignored"}
        # Meta usually supplies an id; if it doesn't, synthesize a stable one from the
        # content so a redelivered id-less echo still dedupes (no duplicate timeline rows /
        # repeated re-pause after a hand-back).
        eid = e.get("id") or _synthetic_echo_id(customer_wa, e.get("timestamp"), e.get("text"))
        if not self._reserve(eid):
            return {"action": "duplicate", "id": eid}
        committed = False
        try:
            org_id = self._org_resolver(e.get("phone_number_id"))
            contact = self._repo.upsert_contact(org_id=org_id, wa_id=customer_wa, name=None)
            conversation = self._repo.get_or_create_conversation(org_id=org_id, contact=contact)
            self._repo.add_message(conversation=conversation, direction="outbound",
                                   text=(e.get("text") or ""), wa_message_id=eid,
                                   status="sent", sent_by="human:whatsapp_app")
            self._mark_handoff(conversation, org_id=org_id, wa_id=customer_wa,
                               by="whatsapp_app", ttl_seconds=self._app_ttl,
                               assigned_to="whatsapp_app")
            self._commit(eid)
            committed = True
            return {"action": "echo_recorded_ai_paused", "contact_id": str(contact.id)}
        finally:
            if not committed:
                self._release(eid)

    async def handle_message(self, m: dict) -> dict:
        wamid = m.get("id")
        # Reserve up front (dedupes concurrent + redelivered), but only COMMIT after the
        # reply succeeds — a failure mid-processing releases the id so Meta's retry can
        # re-drive it instead of being silently dropped as a "duplicate".
        if not self._reserve(wamid):
            return {"action": "duplicate", "id": wamid}
        committed = False
        try:
            org_id = self._org_resolver(m.get("phone_number_id"))
            wa_id, text = m.get("from"), (m.get("text") or "")
            contact = self._repo.upsert_contact(org_id=org_id, wa_id=wa_id, name=m.get("name"))
            conversation = self._repo.get_or_create_conversation(org_id=org_id, contact=contact)
            register_inbound(conversation, now=utcnow())
            self._repo.add_message(conversation=conversation, direction="inbound", text=text,
                                   wa_message_id=wamid, status="received")

            result = await self._handle_message_body(m, org_id, wa_id, text, contact, conversation)
            self._commit(wamid)  # terminal decision reached (replied / paused / blocked / opted-out)
            committed = True
            return result
        finally:
            if not committed:
                self._release(wamid)

    async def _handle_message_body(self, m, org_id, wa_id, text, contact, conversation) -> dict:
        if self._protector is not None:
            verdict = self._protector.assess_submission({"message": text}, identifier=wa_id)
            if not verdict.allowed:
                return {"action": "blocked", "reason": verdict.reason}

        if consent_service.is_stop_keyword(text):
            consent_service.handle_stop(self._repo, contact, source_text=text)
            return {"action": "opted_out", "contact_id": str(contact.id)}

        # A user-initiated message authorizes service replies in the 24h window.
        # Record it once as auditable consent (never override a prior STOP).
        if not contact.is_unsubscribed and not contact.is_opted_in:
            consent_service.opt_in(self._repo, contact, source="whatsapp_inbound",
                                   legal_basis="user_initiated_session")

        # AI autopilot off (human takeover, from any source) -> stay SILENT. The inbound
        # is recorded and the window refreshed, but no auto-reply is generated or sent.
        if self._ai_paused(conversation, org_id, wa_id):
            return {"action": "ai_paused", "contact_id": str(contact.id)}

        result = await self._reply.answer(text, org_id=org_id, contact=contact, conversation=conversation)
        if getattr(result, "handoff", False):
            # Escalation -> pause the AI so follow-up messages also route to the human.
            self._mark_handoff(conversation, org_id=org_id, wa_id=wa_id, by="escalation")
            return {"action": "handoff", "reason": getattr(result, "reason", "escalation")}

        req = OutboundRequest(contact=contact, conversation=conversation, intent="reply",
                              text=result.reply, now=utcnow())
        sent = await send_outbound(req, bsp=self._bsp, pacer=self._pacer, quality_watch=self._quality)
        self._repo.add_message(conversation=conversation, direction="outbound", text=result.reply,
                               status=sent.disposition.value, sent_by="agent_ai",
                               wa_message_id=sent.send_result.message_id if sent.send_result else None)
        return {"action": "replied", "disposition": sent.disposition.value}

    async def handle_status(self, s: dict) -> dict:
        message = self._repo.find_message(s.get("id"))
        if message is not None:
            message["status"] = s.get("status")
        kind = _STATUS_TO_QUALITY.get(s.get("status"))
        number = self._repo.number_for(s.get("phone_number_id"))
        if kind and number is not None and self._quality_repo is not None:
            quality_watch.ingest_signal(number, kind, repo=self._quality_repo)
        return {"action": "status", "status": s.get("status")}

    async def process(self, body: dict) -> dict:
        results = [await self.handle_message(m) for m in iter_inbound_messages(body)]
        results += [await self.handle_echo(e) for e in iter_message_echoes(body)]
        results += [await self.handle_status(s) for s in iter_statuses(body)]
        return {"processed": len(results), "results": results}
