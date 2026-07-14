"""Smart Triggers — When→Then automations over the CRM's events.

A thin, deterministic rules engine: on a domain event (new lead, Meta lead, stage
change, sequence end) it runs each enabled automation's action (start/stop a
sequence, move stage). Actions are injected callbacks so the engine stays decoupled
from the repo and is unit-testable.

Phase: 6.
"""

from __future__ import annotations

from app.automation.engine import (
    ACTIONS,
    TRIGGERS,
    Automation,
    AutomationEngine,
    InMemoryAutomationStore,
)
from app.automation.scenario_packs import PACKS, apply_pack, is_enabled

__all__ = [
    "ACTIONS",
    "PACKS",
    "TRIGGERS",
    "Automation",
    "AutomationEngine",
    "InMemoryAutomationStore",
    "apply_pack",
    "is_enabled",
]
