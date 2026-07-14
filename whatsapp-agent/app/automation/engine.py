"""Automation store + engine for Smart Triggers (When→Then)."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field, replace
from typing import Any, Callable

# Events that can fire an automation. The voice_* events arrive from the separate
# voice-agent repo via the signed bridge; whatsapp_intent fires when an inbound chat
# signals an intent (e.g. "talk to support"). (Phase 7.)
TRIGGERS = ("new_lead", "meta_lead", "stage_changed", "sequence_ended",
            "call_completed", "voice_intent", "whatsapp_intent")
# Actions an automation can take. place_call / request_callback reach the voice repo
# through the bridge client (WA -> Voice).
ACTIONS = ("start_sequence", "move_stage", "stop_sequence", "place_call", "request_callback")


@dataclass(slots=True)
class Automation:
    id: str
    org_id: str
    name: str
    when: str                       # one of TRIGGERS
    then: str                       # one of ACTIONS
    params: dict = field(default_factory=dict)   # e.g. {"sequence_key": ..} / {"stage": ..}
    enabled: bool = True
    # Optional filter on the event context: every key must equal-match before the rule
    # fires (e.g. {"disposition": "appointment_booked"} so only booked calls confirm).
    match: dict = field(default_factory=dict)


class InMemoryAutomationStore:
    """Per-org automations (prod: an `automations` table with the same surface)."""

    def __init__(self) -> None:
        self._rows: dict[str, Automation] = {}

    def list(self, org_id: str) -> list[Automation]:
        return [a for a in self._rows.values() if a.org_id == org_id]

    def get(self, automation_id: str) -> Automation | None:
        return self._rows.get(automation_id)

    def add(self, automation: Automation) -> Automation:
        if not automation.id:
            automation = replace(automation, id=str(uuid.uuid4()))
        self._rows[automation.id] = automation
        return automation

    def toggle(self, automation_id: str, enabled: bool) -> Automation | None:
        a = self._rows.get(automation_id)
        if a is not None:
            a.enabled = enabled
        return a

    def delete(self, automation_id: str) -> bool:
        return self._rows.pop(automation_id, None) is not None


# An action callback: (org_id, event_context, params) -> result (None == no-op/failed).
ActionFn = Callable[[str, dict, dict], Any]


class AutomationEngine:
    def __init__(self, *, store: InMemoryAutomationStore, actions: dict[str, ActionFn]) -> None:
        self._store = store
        self._actions = actions

    def dispatch(self, org_id: str, trigger: str, context: dict) -> list[dict]:
        """Run every enabled automation whose ``when`` matches ``trigger``; return a
        record of what fired (for logging / the activity feed)."""
        fired: list[dict] = []
        for a in self._store.list(org_id):
            if not a.enabled or a.when != trigger:
                continue
            # Optional context filter: skip unless every match key equals the event's value.
            if a.match and any(context.get(k) != v for k, v in a.match.items()):
                continue
            fn = self._actions.get(a.then)
            result = None
            if fn is not None:
                try:
                    result = fn(org_id, context, a.params)
                except Exception:  # an automation must never break the triggering action
                    result = None
            fired.append({"automation_id": a.id, "name": a.name, "action": a.then,
                          "ok": result is not None})
        return fired
