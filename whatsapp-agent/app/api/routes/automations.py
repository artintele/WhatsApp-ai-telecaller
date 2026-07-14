"""Smart Triggers API — When→Then automations (org-scoped).

Reads are open to any operator; create/toggle/delete are admin-only. Org comes from
the session. The builder reads /automations/meta for the trigger/action vocab +
available sequences and stages.

Phase: 6.
"""

from __future__ import annotations

from pydantic import BaseModel

from fastapi import APIRouter, Depends, HTTPException

from app.api.deps import get_automation_store, get_repo, require_admin, require_operator
from app.api.routes.conversations import STAGES
from app.api.schemas import OperatorOut
from app.automation import ACTIONS, PACKS, TRIGGERS, Automation, apply_pack, is_enabled
from app.integrations.voice_bridge.client import CALL_PURPOSES

router = APIRouter(tags=["automations"])


class AutomationIn(BaseModel):
    name: str
    when: str
    then: str
    params: dict = {}
    match: dict = {}   # optional event-context filter, e.g. {"disposition": "appointment_booked"}


class ToggleIn(BaseModel):
    enabled: bool


def _out(a: Automation) -> dict:
    return {"id": a.id, "name": a.name, "when": a.when, "then": a.then,
            "params": a.params, "enabled": a.enabled, "match": a.match}


@router.get("/automations")
def list_automations(operator: OperatorOut = Depends(require_operator), store=Depends(get_automation_store)):
    return [_out(a) for a in store.list(operator.org_id)]


@router.get("/automations/meta")
def automations_meta(operator: OperatorOut = Depends(require_operator), repo=Depends(get_repo)):
    seqs = [{"key": s["key"], "name": s["name"]} for s in repo.list_sequences(org_id=operator.org_id)]
    return {"triggers": list(TRIGGERS), "actions": list(ACTIONS), "stages": list(STAGES),
            "sequences": seqs, "purposes": list(CALL_PURPOSES)}


@router.post("/automations", status_code=201)
def create_automation(body: AutomationIn, operator: OperatorOut = Depends(require_admin),
                      store=Depends(get_automation_store)):
    if body.when not in TRIGGERS:
        raise HTTPException(status_code=400, detail=f"when must be one of {TRIGGERS}")
    if body.then not in ACTIONS:
        raise HTTPException(status_code=400, detail=f"then must be one of {ACTIONS}")
    a = store.add(Automation(id="", org_id=operator.org_id, name=body.name, when=body.when,
                             then=body.then, params=body.params, match=body.match))
    return _out(a)


@router.get("/scenario-packs")
def list_scenario_packs(operator: OperatorOut = Depends(require_operator),
                        store=Depends(get_automation_store)):
    """Opt-in per-vertical playbooks (sequences + triggers) and whether each is enabled."""
    return [{"key": p.key, "name": p.name, "vertical": p.vertical, "description": p.description,
             "enabled": is_enabled(store, operator.org_id, p)} for p in PACKS.values()]


@router.post("/scenario-packs/{pack_key}/enable", status_code=201)
def enable_scenario_pack(pack_key: str, operator: OperatorOut = Depends(require_admin),
                         repo=Depends(get_repo), store=Depends(get_automation_store)):
    pack = PACKS.get(pack_key)
    if pack is None:
        raise HTTPException(status_code=404, detail="scenario pack not found")
    return apply_pack(repo, store, operator.org_id, pack)


@router.post("/automations/{automation_id}/toggle")
def toggle_automation(automation_id: str, body: ToggleIn,
                      operator: OperatorOut = Depends(require_admin), store=Depends(get_automation_store)):
    a = store.get(automation_id)
    if a is None or a.org_id != operator.org_id:
        raise HTTPException(status_code=404, detail="automation not found")
    return _out(store.toggle(automation_id, body.enabled))


@router.delete("/automations/{automation_id}", status_code=204)
def delete_automation(automation_id: str, operator: OperatorOut = Depends(require_admin),
                      store=Depends(get_automation_store)) -> None:
    a = store.get(automation_id)
    if a is None or a.org_id != operator.org_id:
        raise HTTPException(status_code=404, detail="automation not found")
    store.delete(automation_id)
