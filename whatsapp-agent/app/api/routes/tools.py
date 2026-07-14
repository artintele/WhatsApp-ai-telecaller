"""Neural Engine — per-org automation tool config (enable flags + settings).

Surfaces the automation modules that power the CRM as toggleable cards. AI Calling
is intentionally NOT here (built as a separate agent). Email Connect carries AWS-SES
settings (from-address / display name) but performs no real send here — config only.
Org comes from the session.

Phase: 6.
"""

from __future__ import annotations

from pydantic import BaseModel

from fastapi import APIRouter, Depends, HTTPException

from app.api.deps import get_tools_config, require_admin, require_operator
from app.api.schemas import OperatorOut

router = APIRouter(tags=["tools"])

# Catalogue of modules (no AI Calling — separate agent). `settings` lists editable keys.
TOOLS = [
    {"key": "auto_followup", "title": "Auto Follow-Up",
     "description": "Intelligently follows up with unresponsive leads using drip sequences."},
    {"key": "bulk_message", "title": "Bulk Message",
     "description": "Massive bulk WhatsApp campaigns to thousands of leads — through the protection layer."},
    {"key": "bump_message", "title": "Bump Message",
     "description": "Nudge quiet threads back to life with a gentle bump."},
    {"key": "email_connect", "title": "Email Connect",
     "description": "Outbound email via AWS SES: verified from-address + display name.",
     "settings": ["from_address", "display_name"]},
    {"key": "lead_data", "title": "Lead Data",
     "description": "Automatically extracts and stores structured data from each lead."},
    {"key": "sales_agent", "title": "Sales Agent",
     "description": "AI sales rep: answers, recommends, qualifies, books demos, follows up 24/7."},
    {"key": "scheduling_agent", "title": "Scheduling Agent",
     "description": "Suggests slots, confirms meetings, sends reminders, handles reschedules."},
    {"key": "neural_customizer", "title": "Neural Customizer",
     "description": "Request bespoke AI logic tailored to your industry.", "external": True},
]
_META = {t["key"]: t for t in TOOLS}
_DEFAULT_OFF = {"email_connect", "neural_customizer"}


class ToolUpdate(BaseModel):
    enabled: bool | None = None
    settings: dict | None = None


def _org_state(store: dict, org_id: str) -> dict:
    return store.setdefault(org_id, {
        t["key"]: {"enabled": t["key"] not in _DEFAULT_OFF, "settings": {}} for t in TOOLS
    })


def _view(state: dict) -> list[dict]:
    return [{**meta, **state.get(key, {"enabled": False, "settings": {}})}
            for key, meta in _META.items()]


@router.get("/tools")
def list_tools(operator: OperatorOut = Depends(require_operator), store=Depends(get_tools_config)):
    return {"tools": _view(_org_state(store, operator.org_id))}


@router.put("/tools/{key}")
def update_tool(key: str, body: ToolUpdate, operator: OperatorOut = Depends(require_admin),
                store=Depends(get_tools_config)):
    if key not in _META:
        raise HTTPException(status_code=404, detail="unknown tool")
    state = _org_state(store, operator.org_id)[key]
    if body.enabled is not None:
        state["enabled"] = body.enabled
    if body.settings is not None:
        state["settings"] = {**state.get("settings", {}), **body.settings}
    return {**_META[key], **state}
