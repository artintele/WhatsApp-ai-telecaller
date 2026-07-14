"""Buy-intent tuning — per-org threshold + a live score tester for the console.

`GET /config` and `POST /score` are open to any operator (agents can preview);
`PUT /config` changes the threshold and is admin-only. Org is taken from the
session, so an operator only ever tunes their own org.

Phase: 6.
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from fastapi import APIRouter, Depends

from app.api.deps import get_buy_intent_evaluator, require_admin, require_operator
from app.api.schemas import OperatorOut
from app.sales.buy_intent import DEFAULT_THRESHOLD, set_org_threshold, threshold_for

router = APIRouter(tags=["buy-intent"])


class ThresholdRequest(BaseModel):
    threshold: float = Field(ge=0.0, le=1.0)


class ScoreRequest(BaseModel):
    text: str


@router.get("/buy-intent/config")
def get_config(operator: OperatorOut = Depends(require_operator)):
    return {"org_id": operator.org_id, "threshold": threshold_for(operator.org_id),
            "default_threshold": DEFAULT_THRESHOLD}


@router.put("/buy-intent/config")
def set_config(body: ThresholdRequest, operator: OperatorOut = Depends(require_admin)):
    threshold = set_org_threshold(operator.org_id, body.threshold)
    return {"org_id": operator.org_id, "threshold": threshold, "default_threshold": DEFAULT_THRESHOLD}


@router.post("/buy-intent/score")
def score(body: ScoreRequest, operator: OperatorOut = Depends(require_operator),
          evaluator=Depends(get_buy_intent_evaluator)):
    d = evaluator.evaluate(operator.org_id, body.text)
    return {"score": d.score, "threshold": d.threshold, "is_buy_intent": d.is_buy_intent,
            "emotion": d.emotion, "intent": d.intent, "signals": d.signals}
