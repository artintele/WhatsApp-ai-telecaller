"""In-memory operator-dashboard data source (MOCK mode).

Seeds representative contacts/conversations/sequences/broadcasts/templates/numbers
so every read endpoint returns data with no DB. Mutations update the in-memory
state; ``post_reply`` routes a human reply through the real anti-ban gate (MockBSP).
Production swaps a DB-backed repository with the same method surface.

Serializers return only allowlisted fields — no secrets.

Phase: 4.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from types import SimpleNamespace

from app.antiban.gate import OutboundRequest, send_outbound
from app.antiban.pacing import StubPacer
from app.bsp.providers.mock import MockBSP
from app.rag.classify import classify
from app.rag.language import detect
from app.sales.buy_intent import evaluate as evaluate_buy_intent
from app.utils.time_windows import is_window_open, utcnow


def _circuit_breaker(number: dict) -> dict:
    if number["status"] == "paused":
        return {"state": "paused", "reason": "quality circuit breaker"}
    if number["quality_rating"] == "YELLOW":
        return {"state": "throttled", "reason": "yellow quality rating"}
    return {"state": "ok", "reason": None}


class MockOperatorRepository:
    def __init__(self, *, control=None) -> None:
        # Shared AI-pause control (console <-> live inbound path). Optional so the repo
        # can still be built standalone in tests.
        self._control = control
        self._bsp = MockBSP()
        self._msg_seq = 100
        self._lead_seq = 0
        now = utcnow()
        self._contacts = {
            "c1": {"id": "c1", "wa_id": "919812345670", "profile_name": "Asha", "vertical": "education",
                   "opted_in": True, "unsubscribed": False, "opted_in_at": now - timedelta(days=3),
                   "last_emotion": "interested", "last_intent": "inquiry", "tags": ["lead"],
                   "consent_events": [{"event_type": "opt_in", "source": "website_form",
                                       "occurred_at": now - timedelta(days=3)}]},
            "c2": {"id": "c2", "wa_id": "919812345671", "profile_name": "Rohit", "vertical": "bfsi",
                   "opted_in": True, "unsubscribed": False, "opted_in_at": now - timedelta(days=10),
                   "last_emotion": "frustrated", "last_intent": "complaint", "tags": ["vip"],
                   "consent_events": [{"event_type": "opt_in", "source": "import",
                                       "occurred_at": now - timedelta(days=10)}]},
            "c3": {"id": "c3", "wa_id": "919812345672", "profile_name": "Meena", "vertical": "education",
                   "opted_in": False, "unsubscribed": True, "opted_in_at": None,
                   "last_emotion": "churn_risk", "last_intent": "cancellation", "tags": [],
                   "consent_events": [{"event_type": "stop", "source": "whatsapp_inbound",
                                       "occurred_at": now - timedelta(days=1)}]},
        }
        self._conversations = {
            "conv1": {"id": "conv1", "contact_id": "c1", "vertical": "education", "state": "open",
                      "window_expires_at": now + timedelta(hours=12), "assigned_to": None,
                      "last_inbound_at": now - timedelta(hours=1), "last_outbound_at": now - timedelta(hours=1),
                      "messages": [
                          {"id": "msg-1", "direction": "inbound", "type": "text",
                           "body": "Hi, what's the course fee?", "status": "received",
                           "sent_by": None, "language": "en", "emotion": "price_sensitive",
                           "created_at": now - timedelta(hours=1)},
                          {"id": "msg-2", "direction": "outbound", "type": "text",
                           "body": "The course fee is ₹4,999.", "status": "delivered",
                           "sent_by": "agent_ai", "language": "en", "emotion": None,
                           "created_at": now - timedelta(minutes=58)},
                      ]},
            "conv2": {"id": "conv2", "contact_id": "c2", "vertical": "bfsi", "state": "handoff",
                      "window_expires_at": now + timedelta(hours=6), "assigned_to": "operator",
                      "last_inbound_at": now - timedelta(minutes=20), "last_outbound_at": None,
                      "messages": [{"id": "msg-3", "direction": "inbound", "type": "text",
                                    "body": "This is unacceptable!", "status": "received",
                                    "sent_by": None, "language": "en", "emotion": "frustrated",
                                    "created_at": now - timedelta(minutes=20)}]},
        }
        self._sequences = {
            "seq1": {"id": "seq1", "key": "incomplete_form_nudge", "name": "Incomplete form nudge",
                     "vertical": "education", "is_active": True,
                     "steps": [{"offset_hours": 0, "text": "Just one step left!", "template_name": None},
                               {"offset_hours": 24, "text": None, "template_name": "form_followup"}]},
        }
        self._enrollments = {
            "e1": {"id": "e1", "sequence_id": "seq1", "contact_id": "c1", "state": "active",
                   "current_step": 1, "next_run_at": now + timedelta(hours=23),
                   "enrolled_at": now - timedelta(hours=1), "completed_at": None},
            "e2": {"id": "e2", "sequence_id": "seq1", "contact_id": "c2", "state": "completed",
                   "current_step": 2, "next_run_at": None, "enrolled_at": now - timedelta(days=2),
                   "completed_at": now - timedelta(days=1)},
        }
        self._templates = {
            "t1": {"id": "t1", "name": "appointment_reminder_24h", "language": "en", "category": "UTILITY",
                   "status": "APPROVED", "quality_rating": "GREEN", "block_rate": 0.004, "report_rate": 0.0,
                   "sent": 1200, "delivered": 1180, "body_text": "Reminder: your demo is at {{1}}.",
                   "components_summary": "body(1 param)"},
            "t2": {"id": "t2", "name": "diwali_promo", "language": "hi", "category": "MARKETING",
                   "status": "PENDING", "quality_rating": None, "block_rate": 0.0, "report_rate": 0.0,
                   "sent": 0, "delivered": 0, "body_text": "त्योहार ऑफर: {{1}}", "components_summary": "body(1 param)"},
        }
        self._broadcasts = {
            "b1": {"id": "b1", "name": "August promo", "vertical": "education", "status": "running",
                   "template_id": "t1", "send_rate_per_minute": 60, "total_recipients": 5000,
                   "sent": 3200, "delivered": 3100, "failed": 40, "blocked": 12, "reported": 1, "converted": 240,
                   "scheduled_at": now - timedelta(hours=2), "started_at": now - timedelta(hours=2),
                   "completed_at": None},
        }
        self._numbers = {
            "n1": {"id": "n1", "label": "Primary", "display_phone": "+919812340001", "waba_id": "waba-1",
                   "status": "active", "quality_rating": "GREEN", "messaging_limit_tier": "TIER_10K",
                   "daily_send_cap": 10000, "warmup_started_at": now - timedelta(days=20),
                   "recent_quality_events": []},
            "n2": {"id": "n2", "label": "Warming-1", "display_phone": "+919812340002", "waba_id": "waba-1",
                   "status": "warming", "quality_rating": "GREEN", "messaging_limit_tier": "TIER_1K",
                   "daily_send_cap": 250, "warmup_started_at": now - timedelta(days=1),
                   "recent_quality_events": []},
            "n3": {"id": "n3", "label": "Cooling", "display_phone": "+919812340003", "waba_id": "waba-1",
                   "status": "paused", "quality_rating": "RED", "messaging_limit_tier": "TIER_1K",
                   "daily_send_cap": 0, "warmup_started_at": now - timedelta(days=5),
                   "recent_quality_events": [{"event_type": "quality_update", "old_value": "GREEN",
                                              "new_value": "RED", "occurred_at": now - timedelta(hours=3)},
                                             {"event_type": "quality_update", "old_value": "active",
                                              "new_value": "paused", "occurred_at": now - timedelta(hours=3)}]},
        }
        # Stamp every seeded record with its tenant (all demo data is org-demo).
        # Stamp seeded records with the operator's tenant org — the SAME org the operator
        # session carries (used for reads) AND the one the live inbound path resolves to
        # (see get_inbound_processor). Aligning all three on one value means the console
        # and the InboundProcessor key the shared AI-pause control identically, instead of
        # a hardcoded "org-demo" that silently mismatched a non-default DEFAULT/OPERATOR org.
        from app.core.config import get_settings

        seed_org = get_settings().operator_org_id or "org-demo"
        for bucket in (self._contacts, self._conversations, self._sequences, self._enrollments,
                       self._broadcasts, self._templates, self._numbers):
            for record in bucket.values():
                record.setdefault("org_id", seed_org)
        # AI autopilot defaults on, except where a human already took over (handoff).
        for conv in self._conversations.values():
            conv.setdefault("ai_enabled", conv["state"] != "handoff")
            conv.setdefault("stage", "new_lead")  # CRM pipeline stage

    @staticmethod
    def _org_ok(record: dict | None, org_id: str | None) -> bool:
        return record is not None and (org_id is None or record.get("org_id") == org_id)

    # --- serializers --------------------------------------------------------

    @staticmethod
    def _label(contact: dict) -> str:
        return f"{contact['profile_name']} ({contact['wa_id']})"

    def _contact_summary(self, c: dict) -> dict:
        return {"id": c["id"], "contact_label": self._label(c), "vertical": c["vertical"],
                "consent": {"opted_in": c["opted_in"], "unsubscribed": c["unsubscribed"],
                            "opted_in_at": c["opted_in_at"]},
                "last_emotion": c["last_emotion"], "last_intent": c["last_intent"]}

    def _conv_wa_id(self, conv: dict) -> str | None:
        c = self._contacts.get(conv.get("contact_id"))
        return c.get("wa_id") if c else None

    def _conversation_summary(self, conv: dict) -> dict:
        c = self._contacts[conv["contact_id"]]
        # AI is enabled only if BOTH the local flag and the shared control agree — so a
        # pause from the live path (e.g. a business-app echo) surfaces in the console too.
        ai_enabled = conv.get("ai_enabled", True)
        if self._control is not None and not self._control.is_ai_enabled(conv.get("org_id"), c.get("wa_id")):
            ai_enabled = False
        return {"id": conv["id"], "contact_id": conv["contact_id"], "contact_label": self._label(c),
                "vertical": conv["vertical"], "state": conv["state"],
                "window_open": is_window_open(conv["window_expires_at"], utcnow()),
                "window_expires_at": conv["window_expires_at"], "last_inbound_at": conv["last_inbound_at"],
                "last_outbound_at": conv["last_outbound_at"], "assigned_to": conv["assigned_to"],
                "ai_enabled": ai_enabled,
                "stage": conv.get("stage", "new_lead"),
                "last_emotion": c["last_emotion"], "last_intent": c["last_intent"]}

    def _number_out(self, n: dict) -> dict:
        return {"id": n["id"], "label": n["label"], "display_phone": n["display_phone"],
                "waba_id": n["waba_id"], "status": n["status"], "quality_rating": n["quality_rating"],
                "messaging_limit_tier": n["messaging_limit_tier"], "daily_send_cap": n["daily_send_cap"],
                "warmup": {"state": n["status"], "started_at": n["warmup_started_at"], "cap": n["daily_send_cap"]},
                "circuit_breaker": _circuit_breaker(n)}

    @staticmethod
    def _broadcast_rates(b: dict) -> dict:
        denom = b["delivered"] + b["blocked"] + b["reported"] or 1
        sent = b["sent"] or 1
        return {"delivery": b["delivered"] / sent, "block": b["blocked"] / denom,
                "report": b["reported"] / denom, "conversion": b["converted"] / sent}

    def _broadcast_out(self, b: dict) -> dict:
        return {"id": b["id"], "name": b["name"], "vertical": b["vertical"], "status": b["status"],
                "send_rate_per_minute": b["send_rate_per_minute"], "total_recipients": b["total_recipients"],
                "sent": b["sent"], "delivered": b["delivered"], "failed": b["failed"],
                "rates": self._broadcast_rates(b), "scheduled_at": b["scheduled_at"],
                "started_at": b["started_at"], "completed_at": b["completed_at"]}

    def _sequence_out(self, s: dict) -> dict:
        counts = {"active": 0, "completed": 0, "cancelled": 0, "paused": 0}
        for e in self._enrollments.values():
            if e["sequence_id"] == s["id"]:
                counts[e["state"]] = counts.get(e["state"], 0) + 1
        return {"id": s["id"], "key": s["key"], "name": s["name"], "vertical": s["vertical"],
                "is_active": s["is_active"], "steps_count": len(s["steps"]), "enrollments": counts}

    # --- reads --------------------------------------------------------------

    def list_conversations(self, *, org_id=None, status=None, vertical=None, limit=50):
        convs = [c for c in self._conversations.values() if self._org_ok(c, org_id)]
        rows = [self._conversation_summary(c) for c in convs]
        if status:
            rows = [r for r in rows if r["state"] == status]
        if vertical:
            rows = [r for r in rows if r["vertical"] == vertical]
        return rows[:limit]

    def get_conversation(self, conv_id, *, org_id=None):
        conv = self._conversations.get(conv_id)
        if not self._org_ok(conv, org_id):
            return None
        summary = self._conversation_summary(conv)
        summary["contact"] = self._contact_summary(self._contacts[conv["contact_id"]])
        summary["messages"] = list(conv["messages"])
        return summary

    def list_contacts(self, *, org_id=None, vertical=None, q=None, limit=50):
        rows = [c for c in self._contacts.values() if self._org_ok(c, org_id)]
        if vertical:
            rows = [c for c in rows if c["vertical"] == vertical]
        if q:
            rows = [c for c in rows if q.lower() in self._label(c).lower()]
        return [self._contact_summary(c) for c in rows][:limit]

    def get_contact_phone(self, org_id, contact_id):
        """The contact's wa_id/phone (for the voice bridge's place_call/request_callback)."""
        c = self._contacts.get(contact_id)
        if not self._org_ok(c, org_id):
            return None
        return c.get("wa_id")

    def get_contact(self, contact_id, *, org_id=None):
        c = self._contacts.get(contact_id)
        if not self._org_ok(c, org_id):
            return None
        out = self._contact_summary(c)
        out["consent_events"] = list(c["consent_events"])
        out["tags"] = list(c["tags"])
        return out

    def list_sequences(self, *, org_id=None):
        return [self._sequence_out(s) for s in self._sequences.values() if self._org_ok(s, org_id)]

    def get_sequence(self, seq_id, *, org_id=None):
        s = self._sequences.get(seq_id)
        if not self._org_ok(s, org_id):
            return None
        out = self._sequence_out(s)
        out["steps"] = [{"index": i, "offset_hours": float(step["offset_hours"]),
                         "has_text": bool(step.get("text")), "template_name": step.get("template_name")}
                        for i, step in enumerate(s["steps"])]
        return out

    def list_enrollments(self, seq_id, *, org_id=None, state=None):
        rows = [e for e in self._enrollments.values() if e["sequence_id"] == seq_id and self._org_ok(e, org_id)]
        if state:
            rows = [e for e in rows if e["state"] == state]
        return rows

    def list_broadcasts(self, *, org_id=None):
        return [self._broadcast_out(b) for b in self._broadcasts.values() if self._org_ok(b, org_id)]

    def get_broadcast(self, b_id, *, org_id=None):
        b = self._broadcasts.get(b_id)
        if not self._org_ok(b, org_id):
            return None
        out = self._broadcast_out(b)
        out["template_id"] = b["template_id"]
        tmpl = self._templates.get(b["template_id"])
        out["per_template"] = [self._template_out(tmpl)] if tmpl else []
        return out

    def _template_out(self, t: dict) -> dict:
        return {k: t[k] for k in ("id", "name", "language", "category", "status", "quality_rating",
                                  "block_rate", "report_rate", "sent", "delivered")}

    def list_templates(self, *, org_id=None, vertical=None, status=None):
        rows = [t for t in self._templates.values() if self._org_ok(t, org_id)]
        if status:
            rows = [t for t in rows if t["status"] == status]
        return [self._template_out(t) for t in rows]

    def get_template(self, t_id, *, org_id=None):
        t = self._templates.get(t_id)
        if not self._org_ok(t, org_id):
            return None
        out = self._template_out(t)
        out["body_text"] = t["body_text"]
        out["components_summary"] = t["components_summary"]
        return out

    def create_template(self, data: dict, *, org_id: str = "org-demo") -> dict:
        """Submit a new message template. It enters PENDING (Meta must approve it
        before it can be broadcast), mirroring the real WhatsApp template lifecycle."""
        tid = f"t{len(self._templates) + 1}"
        body = data["body_text"]
        n_params = len({m for m in re.findall(r"\{\{(\d+)\}\}", body)})
        self._templates[tid] = {
            "id": tid, "org_id": org_id, "name": data["name"], "language": data.get("language", "en"),
            "category": data.get("category", "MARKETING"), "status": "PENDING", "quality_rating": None,
            "block_rate": 0.0, "report_rate": 0.0, "sent": 0, "delivered": 0, "body_text": body,
            "components_summary": f"body({n_params} param)" if n_params else "body",
        }
        out = self._template_out(self._templates[tid])
        out["body_text"] = body
        out["components_summary"] = self._templates[tid]["components_summary"]
        return out

    def list_numbers(self, *, org_id=None):
        return [self._number_out(n) for n in self._numbers.values() if self._org_ok(n, org_id)]

    def get_number(self, n_id, *, org_id=None):
        n = self._numbers.get(n_id)
        if not self._org_ok(n, org_id):
            return None
        out = self._number_out(n)
        out["recent_quality_events"] = list(n["recent_quality_events"])
        return out

    def analytics_overview(self, *, org_id=None):
        convs = [c for c in self._conversations.values() if self._org_ok(c, org_id)]
        open_count = sum(1 for c in convs if c["state"] == "open")
        handoff_count = sum(1 for c in convs if c["state"] == "handoff")
        msg = {"sent": 0, "delivered": 0, "read": 0, "blocked": 0, "reported": 0, "converted": 0}
        for b in (b for b in self._broadcasts.values() if self._org_ok(b, org_id)):
            for k in ("sent", "delivered", "blocked", "reported", "converted"):
                msg[k] += b[k]
        msg["read"] = int(msg["delivered"] * 0.6)
        denom = msg["delivered"] + msg["blocked"] + msg["reported"] or 1
        sent = msg["sent"] or 1
        statuses = [n["status"] for n in self._numbers.values() if self._org_ok(n, org_id)]
        return {
            "totals": {"contacts": sum(1 for c in self._contacts.values() if self._org_ok(c, org_id)), "conversations_open": open_count,
                       "conversations_handoff": handoff_count},
            "messaging": msg,
            "rates": {"delivery": msg["delivered"] / sent, "read": msg["read"] / (msg["delivered"] or 1),
                      "block": msg["blocked"] / denom, "report": msg["reported"] / denom,
                      "conversion": msg["converted"] / sent},
            "numbers": {"active": statuses.count("active"), "warming": statuses.count("warming"),
                        "paused": statuses.count("paused")},
            "generated_at": utcnow(),
        }

    # --- mutations ----------------------------------------------------------

    def takeover(self, conv_id, operator, *, org_id=None):
        # Human takes over -> AI autopilot off (stays silent until hand-back).
        conv = self._conversations.get(conv_id)
        if not self._org_ok(conv, org_id):
            return None
        conv["state"] = "handoff"
        conv["assigned_to"] = operator
        conv["ai_enabled"] = False
        if self._control is not None:  # silence the live inbound path too
            self._control.pause(conv.get("org_id"), self._conv_wa_id(conv), by="operator")
        return self.get_conversation(conv_id, org_id=org_id)

    def handback(self, conv_id, *, org_id=None):
        # Seamless hand-back -> AI resumes autopilot, thread reopened, unassigned.
        conv = self._conversations.get(conv_id)
        if not self._org_ok(conv, org_id):
            return None
        conv["state"] = "open"
        conv["assigned_to"] = None
        conv["ai_enabled"] = True
        if self._control is not None:
            # Resume only the operator's hold — a business-app/voice takeover (a different
            # holder) must survive a console hand-back.
            self._control.resume(conv.get("org_id"), self._conv_wa_id(conv), by="operator")
        return self.get_conversation(conv_id, org_id=org_id)

    _STAGE_ORDER = ("new_lead", "contacted", "demo_scheduled", "closed_won", "closed_lost", "ignored")

    def pipeline_overview(self, *, org_id=None):
        """Lead counts per CRM stage + assigned/unassigned split (Dashboard intelligence)."""
        convs = [c for c in self._conversations.values() if self._org_ok(c, org_id)]
        stages = {s: 0 for s in self._STAGE_ORDER}
        for c in convs:
            st = c.get("stage", "new_lead")
            stages[st] = stages.get(st, 0) + 1
        unassigned = sum(1 for c in convs if not c.get("assigned_to"))
        total = len(convs)
        return {"total": total, "assigned": total - unassigned, "unassigned": unassigned,
                "stages": stages, "in_pipeline": total - stages.get("ignored", 0)}

    @staticmethod
    def _normalize_phone(phone: str | None) -> str:
        """Digits only, preserving a leading '+'. Lets us dedupe a contact whether
        the number arrives as '+91 98…', '0091-98…' or '9198…'."""
        t = (phone or "").strip()
        plus = t.startswith("+")
        digits = re.sub(r"\D", "", t)
        return f"+{digits}" if plus else digits

    def _create_conversation(self, contact_id, org_id, vertical):
        self._lead_seq += 1
        now = utcnow()
        conv_id = f"lead-conv-{self._lead_seq}"
        self._conversations[conv_id] = {
            "id": conv_id, "org_id": org_id, "contact_id": contact_id, "vertical": vertical,
            "state": "open", "window_expires_at": now + timedelta(hours=24), "assigned_to": None,
            "last_inbound_at": None, "last_outbound_at": None, "ai_enabled": True,
            "stage": "new_lead", "messages": [],
        }
        return self._conversations[conv_id]

    def create_lead(self, *, name, phone, vertical=None, org_id="org-demo"):
        """Manually add a lead: a contact + an open conversation at stage new_lead."""
        self._lead_seq += 1
        cid = f"lead-c-{self._lead_seq}"
        now = utcnow()
        self._contacts[cid] = {
            "id": cid, "org_id": org_id, "wa_id": phone, "profile_name": name or phone,
            "vertical": vertical, "opted_in": True, "unsubscribed": False, "opted_in_at": now,
            "last_emotion": None, "last_intent": None, "tags": ["manual"],
            "consent_events": [{"event_type": "opt_in", "source": "manual_add", "occurred_at": now}],
        }
        conv = self._create_conversation(cid, org_id, vertical)
        return self.get_conversation(conv["id"], org_id=org_id)

    def resolve_contact_conversation(self, org_id, phone, *, vertical=None, name=None):
        """One contact + conversation per (phone, org) — the identity spine that lets a
        call and a chat share a timeline. Returns {contact_id, conversation_id, created}.
        Reused by voice events and any cross-channel entry point (Phase 7)."""
        norm = self._normalize_phone(phone)
        if not norm:
            return None
        key = re.sub(r"\D", "", norm)  # digits only: dedupe '+9198…' and '9198…' as one
        contact = next((c for c in self._contacts.values()
                        if self._org_ok(c, org_id)
                        and re.sub(r"\D", "", c.get("wa_id") or "") == key), None)
        if contact is not None:
            conv = next((cv for cv in self._conversations.values()
                         if self._org_ok(cv, org_id) and cv["contact_id"] == contact["id"]), None)
            if conv is None:
                conv = self._create_conversation(contact["id"], org_id, vertical or contact.get("vertical"))
            return {"contact_id": contact["id"], "conversation_id": conv["id"], "created": False}
        detail = self.create_lead(name=name or norm, phone=norm, vertical=vertical, org_id=org_id)
        return {"contact_id": detail["contact_id"], "conversation_id": detail["id"], "created": True}

    def record_channel_message(self, conv_id, *, channel, direction, body, sent_by=None,
                               msg_type="text", org_id=None):
        """Append a message on a given channel (whatsapp|voice) to the shared timeline.
        Voice call summaries land here so a WhatsApp follow-up can reference them."""
        conv = self._conversations.get(conv_id)
        if not self._org_ok(conv, org_id):
            return None
        self._msg_seq += 1
        now = utcnow()
        msg = {"id": f"msg-{self._msg_seq}", "direction": direction, "channel": channel,
               "type": msg_type, "body": body,
               "status": "received" if direction == "inbound" else "sent",
               "sent_by": sent_by, "language": None, "emotion": None, "created_at": now}
        conv["messages"].append(msg)
        if direction == "inbound":
            conv["last_inbound_at"] = now
        else:
            conv["last_outbound_at"] = now
        return msg

    def import_leads(self, rows, *, org_id="org-demo"):
        """Bulk-create leads, deduping by phone+org (an existing contact is reused, not
        duplicated). Returns the per-lead outcome so the route can fire new_lead for the
        genuinely new ones (e.g. CSV -> place_call)."""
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
        """Best-effort ISO-8601 parse (accepts a trailing 'Z'); None on failure."""
        if not value:
            return None
        if isinstance(value, datetime):
            return value
        try:
            return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except ValueError:
            return None

    def _step_times(self, steps, enrolled_at, anchor_at):
        """Compute each step's send time. A step anchored to 'appointment' fires
        ``anchor_at + offset_hours`` (offset negative => before the appointment, e.g.
        -24 => T-24h); otherwise it's ``enrolled_at + offset_hours``."""
        times = []
        for step in steps:
            offset = timedelta(hours=step.get("offset_hours", 0))
            base = anchor_at if (step.get("anchor") == "appointment" and anchor_at) else enrolled_at
            times.append(base + offset)
        return times

    def enroll_contact(self, org_id, contact_id, sequence_key, anchor_at=None):
        """Start a sequence for a contact (automation action 'start_sequence').

        ``anchor_at`` (e.g. an appointment time) anchors any 'appointment'-anchored
        steps so reminders fire T-24h / T-2h before it, not relative to enrollment."""
        seq = next((s for s in self._sequences.values()
                    if s.get("key") == sequence_key and self._org_ok(s, org_id)), None)
        if seq is None or contact_id is None:
            return None
        self._lead_seq += 1
        enr_id = f"enr-{self._lead_seq}"
        now = utcnow()
        anchor = self._parse_dt(anchor_at)
        schedule = self._step_times(seq.get("steps", []), now, anchor)
        self._enrollments[enr_id] = {
            "id": enr_id, "org_id": org_id, "sequence_id": seq["id"], "contact_id": contact_id,
            "state": "active", "current_step": 0,
            "next_run_at": schedule[0] if schedule else now, "enrolled_at": now,
            "anchor_at": anchor, "schedule": schedule, "completed_at": None,
        }
        return self._enrollments[enr_id]

    def stop_sequences_for_contact(self, org_id, contact_id):
        """Cancel a contact's active enrollments (automation action 'stop_sequence')."""
        stopped = 0
        for e in self._enrollments.values():
            if e["contact_id"] == contact_id and e["state"] == "active" and self._org_ok(e, org_id):
                e["state"] = "cancelled"
                stopped += 1
        return stopped

    def assign_member(self, conv_id, member, *, org_id=None):
        conv = self._conversations.get(conv_id)
        if not self._org_ok(conv, org_id):
            return None
        conv["assigned_to"] = member or None
        return self.get_conversation(conv_id, org_id=org_id)

    def set_stage(self, conv_id, stage, *, org_id=None):
        conv = self._conversations.get(conv_id)
        if not self._org_ok(conv, org_id):
            return None
        conv["stage"] = stage
        return self.get_conversation(conv_id, org_id=org_id)

    def set_ai(self, conv_id, enabled, *, org_id=None):
        conv = self._conversations.get(conv_id)
        if not self._org_ok(conv, org_id):
            return None
        conv["ai_enabled"] = bool(enabled)
        # Turning AI off implies a human is watching; turning it on reopens autopilot.
        if not enabled and conv["state"] == "open":
            conv["state"] = "handoff"
        if self._control is not None:
            wa, org = self._conv_wa_id(conv), conv.get("org_id")
            if enabled:
                self._control.resume(org, wa, by="operator")
            else:
                self._control.pause(org, wa, by="operator")
        return self.get_conversation(conv_id, org_id=org_id)

    async def post_reply(self, conv_id, text, operator, *, org_id=None, kind="text",
                         media_url=None, amount=None, description=None, location_label=None):
        conv = self._conversations.get(conv_id)
        if not self._org_ok(conv, org_id):
            return None
        c = self._contacts[conv["contact_id"]]
        ns_contact = SimpleNamespace(id=c["id"], wa_id=c["wa_id"], is_opted_in=c["opted_in"],
                                     is_unsubscribed=c["unsubscribed"], vertical=c["vertical"])
        ns_conv = SimpleNamespace(window_expires_at=conv["window_expires_at"], state=conv["state"])

        # Composer can send text / media / a payment link / a location — all through
        # the same anti-ban gate (action tools reused for payment + location).
        msg_type, body = "text", text
        if kind == "payment_link":
            from app.actions.payments import MockPaymentProvider
            from app.agent.tools import PaymentLinkTool, ToolContext
            tool = PaymentLinkTool(MockPaymentProvider())
            res = await tool.run({"amount": int(amount or 0), "description": description or "payment"},
                                 ToolContext(org_id=org_id or "org-demo", contact=ns_contact,
                                             conversation=ns_conv, bsp=self._bsp))
            msg_type, body = "payment_link", res.data.get("url", "")
            disposition = res.data.get("disposition", "failed")
            blocked_by = res.data.get("blocked_by")
            reason = res.content
        elif kind == "location":
            from app.agent.tools import LocationTool, ToolContext
            from app.api import deps as _deps
            profile = _deps.get_business_profiles().get(org_id or "org-demo", {})
            res = await LocationTool().run({"label": location_label},
                                           ToolContext(org_id=org_id or "org-demo", contact=ns_contact,
                                                       conversation=ns_conv, bsp=self._bsp, profile=profile))
            msg_type, body = "location", res.data.get("maps_url", "")
            disposition = res.data.get("disposition", "failed")
            blocked_by = res.data.get("blocked_by")
            reason = res.content
        else:
            send_text = text if kind == "text" else f"{text or ''} {media_url or ''}".strip()
            req = OutboundRequest(contact=ns_contact, conversation=ns_conv, intent="operator_reply",
                                  text=send_text, now=utcnow())
            result = await send_outbound(req, bsp=self._bsp, pacer=StubPacer(per_contact_cap=10000))
            msg_type = "media" if kind == "media" else "text"
            body = send_text
            disposition, blocked_by, reason = result.disposition.value, result.blocked_by, result.reason

        self._msg_seq += 1
        message = {"id": f"msg-{self._msg_seq}", "direction": "outbound", "channel": "whatsapp",
                   "type": msg_type, "body": body, "status": disposition,
                   "sent_by": f"human:{operator}", "created_at": utcnow()}
        conv["messages"].append(message)
        conv["last_outbound_at"] = message["created_at"]
        return {"message": message, "disposition": disposition, "reason": reason, "blocked_by": blocked_by}

    def stop_enrollment(self, enr_id, *, org_id=None):
        e = self._enrollments.get(enr_id)
        if not self._org_ok(e, org_id):
            return None
        e["state"] = "cancelled"
        return e

    def pause_broadcast(self, b_id, *, org_id=None):
        b = self._broadcasts.get(b_id)
        if not self._org_ok(b, org_id):
            return None
        b["status"] = "paused"
        return self._broadcast_out(b)

    def pause_number(self, n_id, reason=None, *, org_id=None):
        n = self._numbers.get(n_id)
        if not self._org_ok(n, org_id):
            return None
        n["status"] = "paused"
        n["daily_send_cap"] = 0
        return self._number_out(n)

    def resume_number(self, n_id, *, org_id=None):
        n = self._numbers.get(n_id)
        if not self._org_ok(n, org_id):
            return None
        n["status"] = "warming"
        n["daily_send_cap"] = 50
        return self._number_out(n)

    # --- create (compose/send) ---------------------------------------------

    def create_broadcast(self, data: dict, *, org_id="org-demo") -> dict:
        bid = f"b{len(self._broadcasts) + 1}"
        now = utcnow()
        self._broadcasts[bid] = {
            "id": bid, "org_id": org_id, "name": data["name"], "vertical": data.get("vertical"), "status": "running",
            "template_id": data["template_id"], "send_rate_per_minute": data.get("send_rate_per_minute"),
            "total_recipients": data.get("total_recipients", 1000), "sent": 0, "delivered": 0,
            "failed": 0, "blocked": 0, "reported": 0, "converted": 0,
            "scheduled_at": now, "started_at": now, "completed_at": None,
        }
        return self._broadcast_out(self._broadcasts[bid])

    def create_sequence(self, data: dict, *, org_id: str = "org-demo") -> dict:
        sid = f"seq{len(self._sequences) + 1}"
        self._sequences[sid] = {
            "id": sid, "org_id": org_id, "key": data["key"], "name": data["name"],
            "vertical": data.get("vertical"), "is_active": True, "steps": data.get("steps", []),
        }
        return self._sequence_out(self._sequences[sid])

    # --- MOCK simulators (drive live behaviors for the dashboard) -----------

    def simulate_inbound(self, conv_id: str, text: str, *, org_id: str | None = None) -> dict | None:
        conv = self._conversations.get(conv_id)
        if conv is None:
            return None
        classification = classify(text)
        # Buy-intent against the org's tunable threshold; a crossing routes the
        # hot lead to a human (the AI handoff is disclosed when the human replies).
        decision = evaluate_buy_intent(org_id or "org-demo", text)
        self._msg_seq += 1
        message = {"id": f"msg-{self._msg_seq}", "direction": "inbound", "channel": "whatsapp",
                   "type": "text", "body": text, "status": "received", "sent_by": None,
                   "language": detect(text), "emotion": classification.emotion.value,
                   "created_at": utcnow(),
                   "buy_intent": {"score": decision.score, "threshold": decision.threshold,
                                  "is_buy_intent": decision.is_buy_intent}}
        conv["messages"].append(message)
        conv["last_inbound_at"] = message["created_at"]
        # An inbound message reopens the 24h window.
        conv["window_expires_at"] = message["created_at"] + timedelta(hours=24)
        contact = self._contacts[conv["contact_id"]]
        contact["last_emotion"] = message["emotion"]
        if decision.is_buy_intent:
            conv["last_intent"] = decision.intent
            contact["last_intent"] = decision.intent
            # Escalate a hot lead to a human if the bot is currently on autopilot.
            if conv["state"] == "open":
                conv["state"] = "handoff"
        return message

    def simulate_quality_dip(self, n_id: str) -> dict | None:
        n = self._numbers.get(n_id)
        if n is None:
            return None
        n["recent_quality_events"].insert(
            0, {"event_type": "quality_update", "old_value": n["quality_rating"], "new_value": "RED",
                "occurred_at": utcnow()})
        n["quality_rating"] = "RED"
        n["status"] = "paused"
        n["daily_send_cap"] = 0
        return self._number_out(n)

    def simulate_block_spike(self, b_id: str) -> dict | None:
        b = self._broadcasts.get(b_id)
        if b is None:
            return None
        # Force the block rate well past threshold, then trip the auto-pause.
        b["blocked"] = max(b["blocked"], int((b["delivered"] or 100) * 0.2) + 1)
        b["status"] = "paused"
        return self._broadcast_out(b)
