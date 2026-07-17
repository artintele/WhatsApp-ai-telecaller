"""Appointments API: the operator's calendar view + the shared booking endpoint.

GET /appointments is operator-auth (route-level — this router is registered without
the router-level session dependency). POST /appointments/book is called by the voice
telecaller service, which holds no operator session, so it's guarded by the shared
X-Demo-Key header instead. Both channels (chat + call) book through the same
``AppointmentStore.book`` hard slot-lock, so a taken slot 409s with alternatives.
"""

from __future__ import annotations

from pydantic import BaseModel

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse

from app.api.deps import require_demo_key, require_operator
from app.api.routes import demo
from app.api.schemas import OperatorOut
from app.appointments.store import get_appointment_store

router = APIRouter(tags=["appointments"])


class BookIn(BaseModel):
    slot: str
    phone: str
    name: str | None = None
    via: str = "call"  # "call" | "chat"


@router.get("/appointments")
def list_appointments(operator: OperatorOut = Depends(require_operator)) -> dict:
    store = get_appointment_store()
    return {"open": store.list_open(operator.org_id, limit=12),
            "booked": store.bookings(operator.org_id)}


@router.post("/appointments/book", dependencies=[Depends(require_demo_key)])
def book_appointment(body: BookIn):
    org = demo._org()  # the demo org — same calendar the chat path books against
    store = get_appointment_store()
    if not store.book(org, body.slot, body.phone, name=body.name, via=body.via):
        # Taken or invalid: hand the caller live alternatives so the voice agent can
        # re-offer without another round-trip.
        return JSONResponse(status_code=409, content={
            "ok": False, "reason": "slot_taken", "open": store.list_open(org, limit=6)})
    # Mirror into the demo threads (client confirmation + doctor notification) and
    # best-effort start the appointment-confirm sequence.
    demo.notify_booking(org, slot=body.slot, phone=body.phone, name=body.name, via=body.via)
    return {"ok": True, "slot": body.slot}
