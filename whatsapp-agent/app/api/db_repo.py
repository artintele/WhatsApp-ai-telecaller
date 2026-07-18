"""Postgres-backed operator-dashboard data source (PRODUCTION mode).

The drop-in twin of ``MockOperatorRepository`` (mock_data.py): same method
surface, same return shapes, so every route and the whole console UI work
unchanged. State lives in the migration-managed schema instead of process
memory — a restart loses nothing.

Field mapping notes (mock dict -> model):
- contact.opted_in/unsubscribed  -> Contact.is_opted_in / is_unsubscribed
- contact.last_emotion/intent/tags -> Contact.attributes JSONB
- message.type                   -> Message.message_type
- message.language/emotion/buy_intent -> Message.payload JSONB
- template quality stats         -> Template.attributes JSONB
- broadcast blocked/reported/converted -> Broadcast.stats JSONB
- conversation CRM stage         -> Conversation.stage (migration 0017)

Sessions are short-lived (one per method) via ``session_scope`` so the repo is
safe under uvicorn's threadpool without shared-session hazards.
"""

from __future__ import annotations

import re
import uuid
from datetime import datetime, timedelta
from types import SimpleNamespace

from sqlalchemy import func, select

from app.antiban.gate import OutboundRequest, send_outbound
from app.antiban.pacing import StubPacer
from app.bsp.providers.mock import MockBSP
from app.db.models.broadcast import Broadcast
from app.db.models.consent_event import ConsentEvent
from app.db.models.contact import Contact
from app.db.models.content_asset import ContentAsset
from app.db.models.conversation import Conversation
from app.db.models.message import Message
from app.db.models.number import Number
from app.db.models.playbook import Playbook, PlaybookRun
from app.db.models.quality_event import QualityEvent
from app.db.models.sequence import Sequence, SequenceEnrollment
from app.db.models.template import Template
from app.db.session import session_scope
from app.rag.classify import classify
from app.rag.language import detect
from app.sales.buy_intent import evaluate as evaluate_buy_intent
from app.playbooks.engine import (
    EVENTS as PLAYBOOK_EVENTS,
    ROLES as PLAYBOOK_ROLES,
    instantiate_timeline,
)
from app.services.audience import category_label, resolve_audience
from app.utils.time_windows import is_window_open, utcnow


def _generate_sequence_key(name: str) -> str:
    """Slugify a display name into a stable-ish machine key with a short unique suffix."""
    slug = re.sub(r"[^a-z0-9]+", "_", (name or "sequence").lower()).strip("_") or "sequence"
    return f"{slug[:48]}_{uuid.uuid4().hex[:6]}"


def _circuit_breaker(status: str, quality_rating: str | None) -> dict:
    if status == "paused":
        return {"state": "paused", "reason": "quality circuit breaker"}
    if quality_rating == "YELLOW":
        return {"state": "throttled", "reason": "yellow quality rating"}
    return {"state": "ok", "reason": None}


def _uuid(value) -> uuid.UUID | None:
    """Parse an id that may arrive as a string; None if it isn't a UUID."""
    if isinstance(value, uuid.UUID):
        return value
    try:
        return uuid.UUID(str(value))
    except (ValueError, TypeError, AttributeError):
        return None


class DbOperatorRepository:
    """Same public surface as MockOperatorRepository, persisted in Postgres."""

    def __init__(self, *, control=None, bsp=None) -> None:
        self._control = control
        # Real sends go through the configured BSP; MockBSP keeps local runs safe.
        self._bsp = bsp or MockBSP()

    # --- serializers (mirror mock shapes exactly) ----------------------------

    @staticmethod
    def _label(c: Contact) -> str:
        return f"{c.profile_name or c.wa_id} ({c.wa_id})"

    def _contact_summary(self, c: Contact) -> dict:
        attrs = c.attributes or {}
        return {"id": str(c.id), "contact_label": self._label(c), "vertical": c.vertical,
                "category": c.category or attrs.get("category"),
                "consent": {"opted_in": c.is_opted_in, "unsubscribed": c.is_unsubscribed,
                            "opted_in_at": c.opted_in_at},
                "last_emotion": attrs.get("last_emotion"), "last_intent": attrs.get("last_intent"),
                "tags": list(attrs.get("tags", []))}

    def _conversation_summary(self, s, conv: Conversation, contact: Contact | None = None) -> dict:
        c = contact or s.get(Contact, conv.contact_id)
        ai_enabled = conv.ai_enabled
        if self._control is not None and c is not None and \
                not self._control.is_ai_enabled(conv.org_id, c.wa_id):
            ai_enabled = False
        attrs = (c.attributes or {}) if c else {}
        return {"id": str(conv.id), "contact_id": str(conv.contact_id),
                "contact_label": self._label(c) if c else "?",
                "vertical": conv.vertical, "state": conv.state,
                "window_open": is_window_open(conv.window_expires_at, utcnow()),
                "window_expires_at": conv.window_expires_at,
                "last_inbound_at": conv.last_inbound_at, "last_outbound_at": conv.last_outbound_at,
                "assigned_to": conv.assigned_to, "ai_enabled": ai_enabled,
                "stage": conv.stage or "new_lead",
                "last_emotion": attrs.get("last_emotion"), "last_intent": attrs.get("last_intent")}

    @staticmethod
    def _message_out(m: Message) -> dict:
        payload = m.payload or {}
        out = {"id": str(m.id), "direction": m.direction, "type": m.message_type,
               "body": m.body, "status": m.status, "sent_by": m.sent_by,
               "language": payload.get("language"), "emotion": payload.get("emotion"),
               "created_at": m.created_at}
        if m.channel and m.channel != "whatsapp":
            out["channel"] = m.channel
        if "buy_intent" in payload:
            out["buy_intent"] = payload["buy_intent"]
        return out

    @staticmethod
    def _template_stats(t: Template) -> dict:
        a = t.attributes or {}
        return {"quality_rating": a.get("quality_rating"), "block_rate": a.get("block_rate", 0.0),
                "report_rate": a.get("report_rate", 0.0), "sent": a.get("sent", 0),
                "delivered": a.get("delivered", 0)}

    def _template_out(self, t: Template) -> dict:
        return {"id": str(t.id), "name": t.name, "language": t.language, "category": t.category,
                "status": t.status, **self._template_stats(t)}

    @staticmethod
    def _broadcast_counters(b: Broadcast) -> dict:
        stats = b.stats or {}
        return {"sent": b.sent_count, "delivered": b.delivered_count, "failed": b.failed_count,
                "read": stats.get("read", 0), "blocked": stats.get("blocked", 0),
                "reported": stats.get("reported", 0), "converted": stats.get("converted", 0)}

    @staticmethod
    def _media_out(media: dict | None) -> dict:
        m = media or {}
        return {"type": m.get("type", "none"), "url": m.get("url"),
                "filename": m.get("filename"), "caption": m.get("caption"),
                "link_url": m.get("link_url")}

    def _broadcast_out(self, b: Broadcast) -> dict:
        c = self._broadcast_counters(b)
        denom = c["delivered"] + c["blocked"] + c["reported"] or 1
        sent = c["sent"] or 1
        return {"id": str(b.id), "name": b.name, "vertical": b.vertical, "status": b.status,
                "category": (b.segment or {}).get("category"),
                "send_rate_per_minute": b.send_rate_per_minute,
                "total_recipients": b.total_recipients,
                "sent": c["sent"], "delivered": c["delivered"], "read": c["read"],
                "failed": c["failed"], "media": self._media_out(b.media),
                "rates": {"delivery": c["delivered"] / sent, "block": c["blocked"] / denom,
                          "report": c["reported"] / denom, "conversion": c["converted"] / sent},
                "scheduled_at": b.scheduled_at, "started_at": b.started_at,
                "completed_at": b.completed_at}

    def _number_out(self, n: Number) -> dict:
        return {"id": str(n.id), "label": n.label, "display_phone": n.display_phone,
                "waba_id": n.waba_id, "status": n.status, "quality_rating": n.quality_rating,
                "messaging_limit_tier": n.messaging_limit_tier, "daily_send_cap": n.daily_send_cap,
                "warmup": {"state": n.status, "started_at": n.warmup_started_at,
                           "cap": n.daily_send_cap},
                "circuit_breaker": _circuit_breaker(n.status, n.quality_rating)}

    def _sequence_out(self, s, seq: Sequence) -> dict:
        counts = {"active": 0, "completed": 0, "cancelled": 0, "paused": 0}
        rows = s.execute(
            select(SequenceEnrollment.state, func.count())
            .where(SequenceEnrollment.sequence_id == seq.id)
            .group_by(SequenceEnrollment.state)).all()
        for state, n in rows:
            counts[state] = counts.get(state, 0) + n
        return {"id": str(seq.id), "key": seq.key, "name": seq.name, "vertical": seq.vertical,
                "category": seq.category, "description": seq.description,
                "is_active": seq.is_active, "steps_count": len(seq.steps or []),
                "enrollments": counts}

    @staticmethod
    def _enrollment_out(e: SequenceEnrollment) -> dict:
        return {"id": str(e.id), "org_id": e.org_id, "sequence_id": str(e.sequence_id),
                "contact_id": str(e.contact_id), "state": e.state,
                "current_step": e.current_step, "next_run_at": e.next_run_at,
                "enrolled_at": e.enrolled_at, "anchor_at": e.anchor_at,
                "schedule": e.schedule or [], "completed_at": e.completed_at}

    # --- reads --------------------------------------------------------------

    def list_conversations(self, *, org_id=None, status=None, vertical=None, limit=50):
        with session_scope() as s:
            q = select(Conversation).order_by(Conversation.created_at.desc())
            if org_id:
                q = q.where(Conversation.org_id == org_id)
            if status:
                q = q.where(Conversation.state == status)
            if vertical:
                q = q.where(Conversation.vertical == vertical)
            return [self._conversation_summary(s, c) for c in s.scalars(q.limit(limit))]

    def get_conversation(self, conv_id, *, org_id=None):
        cid = _uuid(conv_id)
        if cid is None:
            return None
        with session_scope() as s:
            conv = s.get(Conversation, cid)
            if conv is None or (org_id and conv.org_id != org_id):
                return None
            contact = s.get(Contact, conv.contact_id)
            summary = self._conversation_summary(s, conv, contact)
            summary["contact"] = self._contact_summary(contact)
            msgs = s.scalars(select(Message).where(Message.conversation_id == conv.id)
                             .order_by(Message.created_at)).all()
            summary["messages"] = [self._message_out(m) for m in msgs]
            return summary

    def list_contacts(self, *, org_id=None, vertical=None, category=None, q=None, limit=50):
        with session_scope() as s:
            stmt = select(Contact).order_by(Contact.created_at.desc())
            if org_id:
                stmt = stmt.where(Contact.org_id == org_id)
            if vertical:
                stmt = stmt.where(Contact.vertical == vertical)
            if category:
                stmt = stmt.where(Contact.category == category)
            rows = s.scalars(stmt).all()
            if q:
                rows = [c for c in rows if q.lower() in self._label(c).lower()]
            return [self._contact_summary(c) for c in rows][:limit]

    def update_contact(self, contact_id, *, org_id=None, category=..., tags=...):
        """Set a contact's audience category and/or tags. Returns the summary or None."""
        cid = _uuid(contact_id)
        if cid is None:
            return None
        with session_scope() as s:
            c = s.get(Contact, cid)
            if c is None or (org_id and c.org_id != org_id):
                return None
            if category is not ...:
                c.category = category or None
            if tags is not ...:
                attrs = dict(c.attributes or {})
                attrs["tags"] = list(tags or [])
                c.attributes = attrs
            s.flush()
            return self._contact_summary(c)

    def audience_categories(self, *, org_id=None):
        """Category vocabulary with live per-category contact counts."""
        from app.services.audience import CATEGORIES

        with session_scope() as s:
            stmt = select(Contact)
            if org_id:
                stmt = stmt.where(Contact.org_id == org_id)
            counts: dict[str, int] = {}
            for c in s.scalars(stmt):
                key = c.category or (c.attributes or {}).get("category")
                if key:
                    counts[key] = counts.get(key, 0) + 1
            return [{**cat, "count": counts.get(cat["key"], 0)} for cat in CATEGORIES]

    def get_contact_phone(self, org_id, contact_id):
        cid = _uuid(contact_id)
        if cid is None:
            return None
        with session_scope() as s:
            c = s.get(Contact, cid)
            if c is None or (org_id and c.org_id != org_id):
                return None
            return c.wa_id

    def get_contact(self, contact_id, *, org_id=None):
        cid = _uuid(contact_id)
        if cid is None:
            return None
        with session_scope() as s:
            c = s.get(Contact, cid)
            if c is None or (org_id and c.org_id != org_id):
                return None
            out = self._contact_summary(c)
            events = s.scalars(select(ConsentEvent).where(ConsentEvent.contact_id == c.id)
                               .order_by(ConsentEvent.occurred_at)).all()
            out["consent_events"] = [{"event_type": e.event_type, "source": e.source,
                                      "occurred_at": e.occurred_at} for e in events]
            out["tags"] = list((c.attributes or {}).get("tags", []))
            return out

    def list_sequences(self, *, org_id=None):
        with session_scope() as s:
            q = select(Sequence).order_by(Sequence.created_at)
            if org_id:
                q = q.where((Sequence.org_id == org_id) | (Sequence.org_id.is_(None)))
            return [self._sequence_out(s, seq) for seq in s.scalars(q)]

    def get_sequence(self, seq_id, *, org_id=None):
        sid = _uuid(seq_id)
        if sid is None:
            return None
        with session_scope() as s:
            seq = s.get(Sequence, sid)
            if seq is None or (org_id and seq.org_id not in (org_id, None)):
                return None
            out = self._sequence_out(s, seq)
            out["steps"] = [{"index": i, "offset_hours": float(step.get("offset_hours", 0)),
                             "has_text": bool(step.get("text")), "text": step.get("text"),
                             "template_name": step.get("template_name"),
                             "template_language": step.get("template_language"),
                             "anchor": step.get("anchor")}
                            for i, step in enumerate(seq.steps or [])]
            return out

    def list_enrollments(self, seq_id, *, org_id=None, state=None):
        sid = _uuid(seq_id)
        if sid is None:
            return []
        with session_scope() as s:
            q = select(SequenceEnrollment).where(SequenceEnrollment.sequence_id == sid)
            if org_id:
                q = q.where(SequenceEnrollment.org_id == org_id)
            if state:
                q = q.where(SequenceEnrollment.state == state)
            out = []
            for e in s.scalars(q):
                row = self._enrollment_out(e)
                contact = s.get(Contact, e.contact_id)
                row["contact_label"] = self._label(contact) if contact else None
                out.append(row)
            return out

    def list_broadcasts(self, *, org_id=None):
        with session_scope() as s:
            q = select(Broadcast).order_by(Broadcast.created_at.desc())
            if org_id:
                q = q.where(Broadcast.org_id == org_id)
            return [self._broadcast_out(b) for b in s.scalars(q)]

    def get_broadcast(self, b_id, *, org_id=None):
        bid = _uuid(b_id)
        if bid is None:
            return None
        with session_scope() as s:
            b = s.get(Broadcast, bid)
            if b is None or (org_id and b.org_id != org_id):
                return None
            out = self._broadcast_out(b)
            out["template_id"] = str(b.template_id)
            tmpl = s.get(Template, b.template_id)
            out["per_template"] = [self._template_out(tmpl)] if tmpl else []
            counters = self._broadcast_counters(b)
            out["blocked"] = counters["blocked"]
            out["reported"] = counters["reported"]
            out["converted"] = counters["converted"]
            out["segment"] = b.segment or {}
            cat = (b.segment or {}).get("category")
            out["audience_label"] = category_label(cat) if cat else (
                f"{b.vertical} contacts" if b.vertical else "All opted-in contacts")
            return out

    def list_templates(self, *, org_id=None, vertical=None, status=None):
        with session_scope() as s:
            q = select(Template).order_by(Template.created_at)
            if org_id:
                q = q.where((Template.org_id == org_id) | (Template.org_id.is_(None)))
            if status:
                q = q.where(Template.status == status)
            return [self._template_out(t) for t in s.scalars(q)]

    def get_template(self, t_id, *, org_id=None):
        tid = _uuid(t_id)
        if tid is None:
            return None
        with session_scope() as s:
            t = s.get(Template, tid)
            if t is None or (org_id and t.org_id not in (org_id, None)):
                return None
            out = self._template_out(t)
            out["body_text"] = t.body_text
            out["components_summary"] = (t.components or {}).get("summary", "body")
            return out

    def create_template(self, data: dict, *, org_id: str = "org-demo") -> dict:
        body = data["body_text"]
        n_params = len({m for m in re.findall(r"\{\{(\d+)\}\}", body)})
        summary = f"body({n_params} param)" if n_params else "body"
        with session_scope() as s:
            t = Template(org_id=org_id, name=data["name"], language=data.get("language", "en"),
                         category=data.get("category", "MARKETING"), status="PENDING",
                         body_text=body, components={"summary": summary},
                         attributes={"quality_rating": None, "block_rate": 0.0,
                                     "report_rate": 0.0, "sent": 0, "delivered": 0})
            s.add(t)
            s.flush()
            out = self._template_out(t)
            out["body_text"] = body
            out["components_summary"] = summary
            return out

    def list_numbers(self, *, org_id=None):
        with session_scope() as s:
            q = select(Number).order_by(Number.created_at)
            if org_id:
                q = q.where((Number.org_id == org_id) | (Number.org_id.is_(None)))
            return [self._number_out(n) for n in s.scalars(q)]

    def get_number(self, n_id, *, org_id=None):
        nid = _uuid(n_id)
        if nid is None:
            return None
        with session_scope() as s:
            n = s.get(Number, nid)
            if n is None or (org_id and n.org_id not in (org_id, None)):
                return None
            out = self._number_out(n)
            events = s.scalars(select(QualityEvent).where(QualityEvent.number_id == n.id)
                               .order_by(QualityEvent.occurred_at.desc()).limit(20)).all()
            out["recent_quality_events"] = [
                {"event_type": e.event_type, "old_value": e.old_value,
                 "new_value": e.new_value, "occurred_at": e.occurred_at} for e in events]
            return out

    def analytics_overview(self, *, org_id=None):
        with session_scope() as s:
            convs = s.scalars(select(Conversation).where(
                Conversation.org_id == org_id) if org_id else select(Conversation)).all()
            open_count = sum(1 for c in convs if c.state == "open")
            handoff_count = sum(1 for c in convs if c.state == "handoff")
            msg = {"sent": 0, "delivered": 0, "read": 0, "blocked": 0, "reported": 0,
                   "converted": 0}
            bq = select(Broadcast)
            if org_id:
                bq = bq.where(Broadcast.org_id == org_id)
            for b in s.scalars(bq):
                c = self._broadcast_counters(b)
                for k in ("sent", "delivered", "blocked", "reported", "converted"):
                    msg[k] += c[k]
            msg["read"] = int(msg["delivered"] * 0.6)
            denom = msg["delivered"] + msg["blocked"] + msg["reported"] or 1
            sent = msg["sent"] or 1
            nq = select(Number)
            if org_id:
                nq = nq.where((Number.org_id == org_id) | (Number.org_id.is_(None)))
            statuses = [n.status for n in s.scalars(nq)]
            cq = select(func.count()).select_from(Contact)
            if org_id:
                cq = cq.where(Contact.org_id == org_id)
            return {
                "totals": {"contacts": s.execute(cq).scalar_one(),
                           "conversations_open": open_count,
                           "conversations_handoff": handoff_count},
                "messaging": msg,
                "rates": {"delivery": msg["delivered"] / sent,
                          "read": msg["read"] / (msg["delivered"] or 1),
                          "block": msg["blocked"] / denom, "report": msg["reported"] / denom,
                          "conversion": msg["converted"] / sent},
                "numbers": {"active": statuses.count("active"),
                            "warming": statuses.count("warming"),
                            "paused": statuses.count("paused")},
                "generated_at": utcnow(),
            }

    # --- mutations ----------------------------------------------------------

    def _conv_and_contact(self, s, conv_id, org_id):
        cid = _uuid(conv_id)
        if cid is None:
            return None, None
        conv = s.get(Conversation, cid)
        if conv is None or (org_id and conv.org_id != org_id):
            return None, None
        return conv, s.get(Contact, conv.contact_id)

    def takeover(self, conv_id, operator, *, org_id=None):
        with session_scope() as s:
            conv, contact = self._conv_and_contact(s, conv_id, org_id)
            if conv is None:
                return None
            conv.state = "handoff"
            conv.assigned_to = operator
            conv.ai_enabled = False
            if self._control is not None and contact is not None:
                self._control.pause(conv.org_id, contact.wa_id, by="operator")
        return self.get_conversation(conv_id, org_id=org_id)

    def handback(self, conv_id, *, org_id=None):
        with session_scope() as s:
            conv, contact = self._conv_and_contact(s, conv_id, org_id)
            if conv is None:
                return None
            conv.state = "open"
            conv.assigned_to = None
            conv.ai_enabled = True
            if self._control is not None and contact is not None:
                self._control.resume(conv.org_id, contact.wa_id, by="operator")
        return self.get_conversation(conv_id, org_id=org_id)

    _STAGE_ORDER = ("new_lead", "contacted", "demo_scheduled", "closed_won", "closed_lost",
                    "ignored")

    def pipeline_overview(self, *, org_id=None):
        with session_scope() as s:
            q = select(Conversation.stage, Conversation.assigned_to)
            if org_id:
                q = q.where(Conversation.org_id == org_id)
            rows = s.execute(q).all()
            stages = {st: 0 for st in self._STAGE_ORDER}
            unassigned = 0
            for stage, assigned in rows:
                stages[stage or "new_lead"] = stages.get(stage or "new_lead", 0) + 1
                if not assigned:
                    unassigned += 1
            total = len(rows)
            return {"total": total, "assigned": total - unassigned, "unassigned": unassigned,
                    "stages": stages, "in_pipeline": total - stages.get("ignored", 0)}

    @staticmethod
    def _normalize_phone(phone: str | None) -> str:
        t = (phone or "").strip()
        plus = t.startswith("+")
        digits = re.sub(r"\D", "", t)
        return f"+{digits}" if plus else digits

    def _new_conversation(self, s, contact_id, org_id, vertical) -> Conversation:
        conv = Conversation(org_id=org_id, contact_id=contact_id,
                            vertical=vertical or "general", state="open",
                            window_expires_at=utcnow() + timedelta(hours=24),
                            ai_enabled=True, stage="new_lead")
        s.add(conv)
        s.flush()
        return conv

    def create_lead(self, *, name, phone, vertical=None, org_id="org-demo"):
        now = utcnow()
        with session_scope() as s:
            # vertical is NOT NULL in the schema; "general" is the neutral bucket.
            contact = Contact(org_id=org_id, wa_id=phone, phone_e164=self._normalize_phone(phone),
                              profile_name=name or phone, vertical=vertical or "general",
                              is_opted_in=True,
                              opted_in_at=now, is_unsubscribed=False,
                              attributes={"tags": ["manual"]})
            s.add(contact)
            s.flush()
            s.add(ConsentEvent(contact_id=contact.id, event_type="opt_in",
                               source="manual_add", occurred_at=now))
            conv = self._new_conversation(s, contact.id, org_id, vertical)
            conv_id = str(conv.id)
        return self.get_conversation(conv_id, org_id=org_id)

    def resolve_contact_conversation(self, org_id, phone, *, vertical=None, name=None):
        norm = self._normalize_phone(phone)
        if not norm:
            return None
        key = re.sub(r"\D", "", norm)
        with session_scope() as s:
            contacts = s.scalars(select(Contact).where(Contact.org_id == org_id)).all()
            contact = next((c for c in contacts
                            if re.sub(r"\D", "", c.wa_id or "") == key), None)
            if contact is not None:
                conv = s.scalars(select(Conversation)
                                 .where(Conversation.org_id == org_id,
                                        Conversation.contact_id == contact.id)
                                 .order_by(Conversation.created_at)).first()
                if conv is None:
                    conv = self._new_conversation(s, contact.id, org_id,
                                                  vertical or contact.vertical)
                return {"contact_id": str(contact.id), "conversation_id": str(conv.id),
                        "created": False}
        detail = self.create_lead(name=name or norm, phone=norm, vertical=vertical,
                                  org_id=org_id)
        return {"contact_id": detail["contact_id"], "conversation_id": detail["id"],
                "created": True}

    def record_channel_message(self, conv_id, *, channel, direction, body, sent_by=None,
                               msg_type="text", org_id=None):
        with session_scope() as s:
            conv, _ = self._conv_and_contact(s, conv_id, org_id)
            if conv is None:
                return None
            now = utcnow()
            m = Message(conversation_id=conv.id, contact_id=conv.contact_id,
                        direction=direction, channel=channel, message_type=msg_type,
                        body=body, status="received" if direction == "inbound" else "sent",
                        sent_by=sent_by)
            s.add(m)
            if direction == "inbound":
                conv.last_inbound_at = now
            else:
                conv.last_outbound_at = now
            s.flush()
            return self._message_out(m)

    def import_leads(self, rows, *, org_id="org-demo"):
        leads = []
        for r in rows:
            phone = (r.get("phone") or "").strip()
            if not phone:
                continue
            res = self.resolve_contact_conversation(
                org_id, phone, vertical=r.get("vertical"),
                name=(r.get("name") or "").strip() or None)
            if res is None:
                continue
            leads.append({**res, "phone": self._normalize_phone(phone)})
        return {"created": sum(1 for x in leads if x["created"]), "leads": leads}

    @staticmethod
    def _parse_dt(value):
        if not value:
            return None
        if isinstance(value, datetime):
            return value
        try:
            return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except ValueError:
            return None

    @staticmethod
    def _step_times(steps, enrolled_at, anchor_at):
        times = []
        for step in steps:
            offset = timedelta(hours=step.get("offset_hours", 0))
            base = anchor_at if (step.get("anchor") == "appointment" and anchor_at) \
                else enrolled_at
            times.append(base + offset)
        return times

    def enroll_contact(self, org_id, contact_id, sequence_key, anchor_at=None):
        cid = _uuid(contact_id)
        if cid is None:
            return None
        with session_scope() as s:
            seq = s.scalars(select(Sequence).where(
                Sequence.key == sequence_key,
                (Sequence.org_id == org_id) | (Sequence.org_id.is_(None)))).first()
            if seq is None:
                return None
            now = utcnow()
            anchor = self._parse_dt(anchor_at)
            schedule = self._step_times(seq.steps or [], now, anchor)
            e = SequenceEnrollment(org_id=org_id, sequence_id=seq.id, contact_id=cid,
                                   state="active", current_step=0,
                                   next_run_at=schedule[0] if schedule else now,
                                   enrolled_at=now, anchor_at=anchor,
                                   schedule=[t.isoformat() for t in schedule])
            s.add(e)
            s.flush()
            return self._enrollment_out(e)

    def stop_sequences_for_contact(self, org_id, contact_id):
        cid = _uuid(contact_id)
        if cid is None:
            return 0
        with session_scope() as s:
            rows = s.scalars(select(SequenceEnrollment).where(
                SequenceEnrollment.contact_id == cid,
                SequenceEnrollment.state == "active",
                SequenceEnrollment.org_id == org_id)).all()
            for e in rows:
                e.state = "cancelled"
            return len(rows)

    def assign_member(self, conv_id, member, *, org_id=None):
        with session_scope() as s:
            conv, _ = self._conv_and_contact(s, conv_id, org_id)
            if conv is None:
                return None
            conv.assigned_to = member or None
        return self.get_conversation(conv_id, org_id=org_id)

    def set_stage(self, conv_id, stage, *, org_id=None):
        with session_scope() as s:
            conv, _ = self._conv_and_contact(s, conv_id, org_id)
            if conv is None:
                return None
            conv.stage = stage
        return self.get_conversation(conv_id, org_id=org_id)

    def set_ai(self, conv_id, enabled, *, org_id=None):
        with session_scope() as s:
            conv, contact = self._conv_and_contact(s, conv_id, org_id)
            if conv is None:
                return None
            conv.ai_enabled = bool(enabled)
            if not enabled and conv.state == "open":
                conv.state = "handoff"
            if self._control is not None and contact is not None:
                if enabled:
                    self._control.resume(conv.org_id, contact.wa_id, by="operator")
                else:
                    self._control.pause(conv.org_id, contact.wa_id, by="operator")
        return self.get_conversation(conv_id, org_id=org_id)

    async def post_reply(self, conv_id, text, operator, *, org_id=None, kind="text",
                         media_url=None, amount=None, description=None, location_label=None):
        with session_scope() as s:
            conv, c = self._conv_and_contact(s, conv_id, org_id)
            if conv is None or c is None:
                return None
            conv_uuid = conv.id
            contact_uuid = c.id
            ns_contact = SimpleNamespace(id=str(c.id), wa_id=c.wa_id, is_opted_in=c.is_opted_in,
                                         is_unsubscribed=c.is_unsubscribed, vertical=c.vertical)
            ns_conv = SimpleNamespace(window_expires_at=conv.window_expires_at, state=conv.state)
            conv_org = conv.org_id

        msg_type, body = "text", text
        if kind == "payment_link":
            from app.actions.payments import MockPaymentProvider
            from app.agent.tools import PaymentLinkTool, ToolContext
            tool = PaymentLinkTool(MockPaymentProvider())
            res = await tool.run({"amount": int(amount or 0),
                                  "description": description or "payment"},
                                 ToolContext(org_id=org_id or conv_org, contact=ns_contact,
                                             conversation=ns_conv, bsp=self._bsp))
            msg_type, body = "payment_link", res.data.get("url", "")
            disposition = res.data.get("disposition", "failed")
            blocked_by = res.data.get("blocked_by")
            reason = res.content
        elif kind == "location":
            from app.agent.tools import LocationTool, ToolContext
            from app.api import deps as _deps
            profile = _deps.get_business_profiles().get(org_id or conv_org, {})
            res = await LocationTool().run({"label": location_label},
                                           ToolContext(org_id=org_id or conv_org,
                                                       contact=ns_contact, conversation=ns_conv,
                                                       bsp=self._bsp, profile=profile))
            msg_type, body = "location", res.data.get("maps_url", "")
            disposition = res.data.get("disposition", "failed")
            blocked_by = res.data.get("blocked_by")
            reason = res.content
        else:
            send_text = text if kind == "text" else f"{text or ''} {media_url or ''}".strip()
            req = OutboundRequest(contact=ns_contact, conversation=ns_conv,
                                  intent="operator_reply", text=send_text, now=utcnow())
            result = await send_outbound(req, bsp=self._bsp,
                                         pacer=StubPacer(per_contact_cap=10000))
            msg_type = "media" if kind == "media" else "text"
            body = send_text
            disposition, blocked_by, reason = (result.disposition.value, result.blocked_by,
                                               result.reason)

        with session_scope() as s:
            m = Message(conversation_id=conv_uuid, contact_id=contact_uuid,
                        direction="outbound", channel="whatsapp", message_type=msg_type,
                        body=body, status=disposition, sent_by=f"human:{operator}")
            s.add(m)
            conv = s.get(Conversation, conv_uuid)
            conv.last_outbound_at = utcnow()
            s.flush()
            message = self._message_out(m)
        return {"message": message, "disposition": disposition, "reason": reason,
                "blocked_by": blocked_by}

    def stop_enrollment(self, enr_id, *, org_id=None):
        eid = _uuid(enr_id)
        if eid is None:
            return None
        with session_scope() as s:
            e = s.get(SequenceEnrollment, eid)
            if e is None or (org_id and e.org_id != org_id):
                return None
            e.state = "cancelled"
            s.flush()
            return self._enrollment_out(e)

    def pause_broadcast(self, b_id, *, org_id=None):
        bid = _uuid(b_id)
        if bid is None:
            return None
        with session_scope() as s:
            b = s.get(Broadcast, bid)
            if b is None or (org_id and b.org_id != org_id):
                return None
            b.status = "paused"
            s.flush()
            return self._broadcast_out(b)

    def pause_number(self, n_id, reason=None, *, org_id=None):
        nid = _uuid(n_id)
        if nid is None:
            return None
        with session_scope() as s:
            n = s.get(Number, nid)
            if n is None or (org_id and n.org_id not in (org_id, None)):
                return None
            n.status = "paused"
            n.daily_send_cap = 0
            s.flush()
            return self._number_out(n)

    def resume_number(self, n_id, *, org_id=None):
        nid = _uuid(n_id)
        if nid is None:
            return None
        with session_scope() as s:
            n = s.get(Number, nid)
            if n is None or (org_id and n.org_id not in (org_id, None)):
                return None
            n.status = "warming"
            n.daily_send_cap = 50
            s.flush()
            return self._number_out(n)

    # --- create (compose/send) ---------------------------------------------

    def create_broadcast(self, data: dict, *, org_id="org-demo") -> dict:
        tid = _uuid(data["template_id"])
        now = utcnow()
        # Build the segment filter (a category shortcut folds into the segment).
        segment = dict(data.get("segment") or {})
        if data.get("category"):
            segment["category"] = data["category"]
        media = dict(data.get("media") or {})
        scheduled = self._parse_dt(data.get("scheduled_at"))
        with session_scope() as s:
            # Resolve the real audience count up front (scrubs opt-outs/DND).
            stmt = select(Contact)
            if org_id:
                stmt = stmt.where(Contact.org_id == org_id)
            audience = resolve_audience(
                list(s.scalars(stmt)), category=segment.get("category"),
                vertical=data.get("vertical") or segment.get("vertical"),
                attributes=segment.get("attributes"))
            # Scheduled for the future => hold as 'scheduled'; otherwise start now.
            future = scheduled is not None and scheduled > now
            b = Broadcast(org_id=org_id, name=data["name"], vertical=data.get("vertical"),
                          template_id=tid, status="scheduled" if future else "running",
                          segment=segment, media=media,
                          send_rate_per_minute=data.get("send_rate_per_minute"),
                          total_recipients=len(audience),
                          scheduled_at=scheduled or now,
                          started_at=None if future else now, stats={})
            s.add(b)
            s.flush()
            return self._broadcast_out(b)

    def create_sequence(self, data: dict, *, org_id: str = "org-demo") -> dict:
        key = data.get("key") or _generate_sequence_key(data["name"])
        with session_scope() as s:
            existing = s.scalars(select(Sequence).where(Sequence.key == key)).first()
            if existing is not None:
                # Idempotent for scenario-pack re-enables: refresh in place.
                existing.name = data["name"]
                existing.vertical = data.get("vertical")
                existing.category = data.get("category")
                existing.description = data.get("description")
                existing.steps = data.get("steps", [])
                existing.is_active = True
                existing.org_id = existing.org_id or org_id
                s.flush()
                return self._sequence_out(s, existing)
            seq = Sequence(org_id=org_id, key=key, name=data["name"],
                           vertical=data.get("vertical"), category=data.get("category"),
                           description=data.get("description"), is_active=True,
                           steps=data.get("steps", []))
            s.add(seq)
            s.flush()
            return self._sequence_out(s, seq)

    def enroll_category(self, org_id, seq_id, category):
        """Enroll every contactable contact in ``category`` into the sequence.

        Idempotent per contact — an existing (non-cancelled) enrollment is skipped.
        """
        sid = _uuid(seq_id)
        if sid is None:
            return None
        with session_scope() as s:
            seq = s.get(Sequence, sid)
            if seq is None or (org_id and seq.org_id not in (org_id, None)):
                return None
            stmt = select(Contact).where(Contact.category == category)
            if org_id:
                stmt = stmt.where(Contact.org_id == org_id)
            contacts = resolve_audience(list(s.scalars(stmt)), category=category)
            now = utcnow()
            enrolled = skipped = 0
            for c in contacts:
                existing = s.scalars(select(SequenceEnrollment).where(
                    SequenceEnrollment.sequence_id == sid,
                    SequenceEnrollment.contact_id == c.id,
                    SequenceEnrollment.state != "cancelled")).first()
                if existing is not None:
                    skipped += 1
                    continue
                schedule = self._step_times(seq.steps or [], now, None)
                s.add(SequenceEnrollment(
                    org_id=org_id, sequence_id=sid, contact_id=c.id, state="active",
                    current_step=0, next_run_at=schedule[0] if schedule else now,
                    enrolled_at=now, schedule=[t.isoformat() for t in schedule]))
                enrolled += 1
            return {"sequence_id": str(sid), "category": category,
                    "enrolled": enrolled, "skipped": skipped}

    # --- playbooks: event-anchored, multi-party follow-ups -----------------

    def _playbook_out(self, s, pb: Playbook) -> dict:
        roles = [t.get("role") for t in (pb.tracks or []) if t.get("role")]
        steps = sum(len(t.get("steps") or []) for t in (pb.tracks or []))
        runs = s.execute(select(func.count()).select_from(PlaybookRun)
                         .where(PlaybookRun.playbook_id == pb.id)).scalar() or 0
        return {"id": str(pb.id), "name": pb.name, "description": pb.description,
                "trigger_event": pb.trigger_event, "is_active": pb.is_active,
                "roles": roles, "steps_count": steps, "runs_count": runs}

    def playbook_vocab(self) -> dict:
        return {"events": PLAYBOOK_EVENTS, "roles": PLAYBOOK_ROLES}

    def list_playbooks(self, *, org_id=None):
        with session_scope() as s:
            q = select(Playbook).order_by(Playbook.created_at)
            if org_id:
                q = q.where((Playbook.org_id == org_id) | (Playbook.org_id.is_(None)))
            return [self._playbook_out(s, pb) for pb in s.scalars(q)]

    def get_playbook(self, pb_id, *, org_id=None):
        pid = _uuid(pb_id)
        if pid is None:
            return None
        with session_scope() as s:
            pb = s.get(Playbook, pid)
            if pb is None or (org_id and pb.org_id not in (org_id, None)):
                return None
            out = self._playbook_out(s, pb)
            out["tracks"] = pb.tracks or []
            return out

    def create_playbook(self, data: dict, *, org_id="org-demo") -> dict:
        with session_scope() as s:
            pb = Playbook(org_id=org_id, name=data["name"], description=data.get("description"),
                          trigger_event=data["trigger_event"], tracks=data.get("tracks", []),
                          is_active=True)
            s.add(pb)
            s.flush()
            return self._playbook_out(s, pb)

    @staticmethod
    def _run_out(run: PlaybookRun) -> dict:
        return {"id": str(run.id), "playbook_id": str(run.playbook_id),
                "trigger_event": run.trigger_event, "status": run.status,
                "anchor_at": run.anchor_at, "created_at": run.created_at,
                "parties": run.parties or {}, "timeline": run.timeline or []}

    def _apply_content_tags(self, s, tracks, tags, org_id):
        """Swap each media step to the best library asset matching the lead's tags."""
        if not tags:
            return tracks
        assets = list(s.scalars(select(ContentAsset).where(
            (ContentAsset.org_id == org_id) | (ContentAsset.org_id.is_(None)))))
        out = []
        for track in tracks:
            steps = []
            for step in track.get("steps") or []:
                media = step.get("media")
                if media:
                    match = next((a for a in assets
                                  if set(a.tags or []) & set(tags)
                                  and (a.kind == media.get("type") or media.get("type") in (None, "link"))),
                                 None)
                    if match:
                        step = {**step, "media": {"type": match.kind, "title": match.title,
                                                  "url": match.url, "caption": match.caption,
                                                  "content_id": str(match.id)}}
                steps.append(step)
            out.append({**track, "steps": steps})
        return out

    def list_playbook_runs(self, *, org_id=None, playbook_id=None, limit=50):
        with session_scope() as s:
            q = select(PlaybookRun).order_by(PlaybookRun.created_at.desc())
            if org_id:
                q = q.where(PlaybookRun.org_id == org_id)
            if playbook_id:
                pid = _uuid(playbook_id)
                if pid is not None:
                    q = q.where(PlaybookRun.playbook_id == pid)
            return [self._run_out(r) for r in s.scalars(q)][:limit]

    def run_playbook(self, org_id, *, playbook_id=None, trigger_event=None,
                     parties=None, anchor_at=None, tags=None):
        """Instantiate a playbook: resolve parties, expand the timeline, persist a run.

        Looks up by explicit ``playbook_id`` or by the first active playbook for
        ``trigger_event``. ``parties`` is a list of {role, label, wa_id, contact_id}.
        ``tags`` (e.g. the lead's surgery) swaps media steps to matching content.
        """
        now = utcnow()
        anchor = self._parse_dt(anchor_at)
        parties_map = {p["role"]: {"label": p.get("label"), "wa_id": p.get("wa_id"),
                                   "contact_id": p.get("contact_id")}
                       for p in (parties or []) if p.get("role") and p.get("wa_id")}
        with session_scope() as s:
            pb = None
            if playbook_id:
                pid = _uuid(playbook_id)
                pb = s.get(Playbook, pid) if pid else None
            elif trigger_event:
                pb = s.scalars(select(Playbook).where(
                    Playbook.trigger_event == trigger_event, Playbook.is_active.is_(True),
                    (Playbook.org_id == org_id) | (Playbook.org_id.is_(None)))
                    .order_by(Playbook.created_at)).first()
            if pb is None or (org_id and pb.org_id not in (org_id, None)):
                return None
            tracks = self._apply_content_tags(s, pb.tracks or [], tags, org_id)
            timeline = instantiate_timeline(tracks, parties=parties_map, anchor_at=anchor, now=now)
            # Serialize send times to ISO + a per-item send state for the dispatcher.
            tl = [{**item, "send_at": item["send_at"].isoformat(), "state": "pending"}
                  for item in timeline]
            run = PlaybookRun(org_id=org_id, playbook_id=pb.id, trigger_event=pb.trigger_event,
                              anchor_at=anchor, parties=parties_map, timeline=tl, status="active")
            s.add(run)
            s.flush()
            return self._run_out(run)

    # --- scheduled send: due-work scan + delivery bookkeeping --------------

    def _window_open_for_wa(self, s, wa_id, now):
        c = s.scalars(select(Contact).where(Contact.wa_id == wa_id)).first()
        if c is None:
            return False, True  # unknown wa_id => internal party, always contactable
        conv = s.scalars(select(Conversation).where(Conversation.contact_id == c.id)
                         .order_by(Conversation.created_at.desc())).first()
        window_open = bool(conv and is_window_open(conv.window_expires_at, now))
        return window_open, bool(c.is_opted_in and not c.is_unsubscribed)

    def due_playbook_items(self, *, org_id=None, now=None):
        now = now or utcnow()
        due = []
        with session_scope() as s:
            q = select(PlaybookRun).where(PlaybookRun.status == "active")
            if org_id:
                q = q.where(PlaybookRun.org_id == org_id)
            for run in s.scalars(q):
                for i, item in enumerate(run.timeline or []):
                    if item.get("state") not in ("pending", "deferred"):
                        continue
                    sa = self._parse_dt(item.get("send_at"))
                    if sa and sa > now:
                        continue
                    window_open, contactable = self._window_open_for_wa(s, item.get("wa_id"), now)
                    due.append({"run_id": str(run.id), "index": i, "role": item.get("role"),
                                "wa_id": item.get("wa_id"), "text": item.get("text"),
                                "template_name": item.get("template_name"),
                                "template_language": item.get("template_language"),
                                "media": item.get("media"),
                                "window_open": window_open, "contactable": contactable})
        return due

    def mark_playbook_item(self, run_id, index, state, *, now=None):
        rid = _uuid(run_id)
        if rid is None:
            return
        with session_scope() as s:
            run = s.get(PlaybookRun, rid)
            if run is None or index >= len(run.timeline or []):
                return
            timeline = list(run.timeline)
            timeline[index] = {**timeline[index], "state": state}
            if state == "sent":
                timeline[index]["sent_at"] = (now or utcnow()).isoformat()
            run.timeline = timeline
            if all(it.get("state") not in ("pending", "deferred") for it in timeline):
                run.status = "completed"

    def due_sequence_steps(self, *, org_id=None, now=None):
        now = now or utcnow()
        due = []
        with session_scope() as s:
            q = select(SequenceEnrollment).where(SequenceEnrollment.state == "active")
            if org_id:
                q = q.where(SequenceEnrollment.org_id == org_id)
            for e in s.scalars(q):
                if e.next_run_at and e.next_run_at > now:
                    continue
                seq = s.get(Sequence, e.sequence_id)
                steps = (seq.steps if seq else None) or []
                if e.current_step >= len(steps):
                    continue
                step = steps[e.current_step]
                c = s.get(Contact, e.contact_id)
                wa = c.wa_id if c else None
                window_open, contactable = self._window_open_for_wa(s, wa, now)
                due.append({"enrollment_id": str(e.id), "role": "patient", "wa_id": wa,
                            "text": step.get("text"), "template_name": step.get("template_name"),
                            "template_language": step.get("template_language"),
                            "media": step.get("media"),
                            "window_open": window_open, "contactable": contactable})
        return due

    def advance_sequence_enrollment(self, enr_id, outcome, *, now=None):
        now = now or utcnow()
        eid = _uuid(enr_id)
        if eid is None:
            return
        with session_scope() as s:
            e = s.get(SequenceEnrollment, eid)
            if e is None:
                return
            if outcome == "suppressed":
                e.state = "cancelled"
                return
            if outcome == "deferred":
                e.next_run_at = now + timedelta(hours=1)
                return
            seq = s.get(Sequence, e.sequence_id)
            steps = (seq.steps if seq else None) or []
            e.current_step += 1
            if e.current_step >= len(steps):
                e.state = "completed"
                e.next_run_at = None
                e.completed_at = now
            else:
                e.next_run_at = now + timedelta(hours=float(steps[e.current_step].get("offset_hours", 24)))

    def activate_due_broadcasts(self, *, org_id=None, now=None):
        now = now or utcnow()
        with session_scope() as s:
            q = select(Broadcast).where(Broadcast.status == "scheduled")
            if org_id:
                q = q.where(Broadcast.org_id == org_id)
            activated = 0
            for b in s.scalars(q):
                if b.scheduled_at and b.scheduled_at > now:
                    continue
                b.status = "running"
                b.started_at = now
                activated += 1
            return activated

    # --- content library ---------------------------------------------------

    @staticmethod
    def _content_out(a: ContentAsset) -> dict:
        return {"id": str(a.id), "kind": a.kind, "title": a.title, "url": a.url,
                "thumbnail_url": a.thumbnail_url, "caption": a.caption,
                "source": a.source, "external_id": a.external_id, "tags": list(a.tags or [])}

    def list_content(self, *, org_id=None, kind=None, tag=None):
        with session_scope() as s:
            q = select(ContentAsset).order_by(ContentAsset.created_at.desc())
            if org_id:
                q = q.where((ContentAsset.org_id == org_id) | (ContentAsset.org_id.is_(None)))
            if kind:
                q = q.where(ContentAsset.kind == kind)
            rows = list(s.scalars(q))
            if tag:
                rows = [a for a in rows if tag in (a.tags or [])]
            return [self._content_out(a) for a in rows]

    def create_content(self, data: dict, *, org_id="org-demo") -> dict:
        with session_scope() as s:
            a = ContentAsset(org_id=org_id, kind=data.get("kind", "link"), title=data["title"],
                             url=data["url"], thumbnail_url=data.get("thumbnail_url"),
                             caption=data.get("caption"), source=data.get("source", "manual"),
                             external_id=data.get("external_id"), tags=data.get("tags", []))
            s.add(a)
            s.flush()
            return self._content_out(a)

    def delete_content(self, content_id, *, org_id=None) -> bool:
        cid = _uuid(content_id)
        if cid is None:
            return False
        with session_scope() as s:
            a = s.get(ContentAsset, cid)
            if a is None or (org_id and a.org_id not in (org_id, None)):
                return False
            s.delete(a)
            return True

    def import_instagram_content(self, assets: list[dict], *, org_id="org-demo") -> dict:
        """Persist reels fetched from Instagram, de-duped on external_id."""
        imported = skipped = 0
        with session_scope() as s:
            existing = {a.external_id for a in s.scalars(select(ContentAsset).where(
                ContentAsset.org_id == org_id, ContentAsset.source == "instagram")) if a.external_id}
            for asset in assets:
                if asset.get("external_id") and asset["external_id"] in existing:
                    skipped += 1
                    continue
                s.add(ContentAsset(org_id=org_id, kind=asset.get("kind", "reel"),
                                   title=asset["title"], url=asset["url"],
                                   thumbnail_url=asset.get("thumbnail_url"),
                                   caption=asset.get("caption"), source="instagram",
                                   external_id=asset.get("external_id"), tags=asset.get("tags", [])))
                imported += 1
        return {"source": "instagram", "imported": imported, "skipped": skipped}

    # --- simulators (kept working in production for the Tools page) ---------

    def simulate_inbound(self, conv_id: str, text: str, *, org_id: str | None = None):
        with session_scope() as s:
            conv, contact = self._conv_and_contact(s, conv_id, org_id)
            if conv is None or contact is None:
                return None
            classification = classify(text)
            decision = evaluate_buy_intent(org_id or conv.org_id, text)
            now = utcnow()
            payload = {"language": detect(text), "emotion": classification.emotion.value,
                       "buy_intent": {"score": decision.score, "threshold": decision.threshold,
                                      "is_buy_intent": decision.is_buy_intent}}
            m = Message(conversation_id=conv.id, contact_id=contact.id, direction="inbound",
                        channel="whatsapp", message_type="text", body=text,
                        status="received", payload=payload)
            s.add(m)
            conv.last_inbound_at = now
            conv.window_expires_at = now + timedelta(hours=24)
            attrs = dict(contact.attributes or {})
            attrs["last_emotion"] = classification.emotion.value
            if decision.is_buy_intent:
                attrs["last_intent"] = decision.intent
                if conv.state == "open":
                    conv.state = "handoff"
            contact.attributes = attrs
            s.flush()
            return self._message_out(m)

    def simulate_quality_dip(self, n_id: str):
        nid = _uuid(n_id)
        if nid is None:
            return None
        with session_scope() as s:
            n = s.get(Number, nid)
            if n is None:
                return None
            s.add(QualityEvent(number_id=n.id, event_type="quality_update",
                               old_value=n.quality_rating, new_value="RED",
                               occurred_at=utcnow()))
            n.quality_rating = "RED"
            n.status = "paused"
            n.daily_send_cap = 0
            s.flush()
            return self._number_out(n)

    def simulate_block_spike(self, b_id: str):
        bid = _uuid(b_id)
        if bid is None:
            return None
        with session_scope() as s:
            b = s.get(Broadcast, bid)
            if b is None:
                return None
            stats = dict(b.stats or {})
            stats["blocked"] = max(stats.get("blocked", 0),
                                   int((b.delivered_count or 100) * 0.2) + 1)
            b.stats = stats
            b.status = "paused"
            s.flush()
            return self._broadcast_out(b)
