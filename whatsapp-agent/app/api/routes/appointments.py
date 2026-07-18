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
    doctor_name: str | None = None
    doctor_phone: str | None = None


@router.get("/appointments")
def list_appointments(operator: OperatorOut = Depends(require_operator)) -> dict:
    store = get_appointment_store()
    return {"open": store.list_open(operator.org_id, limit=12),
            "booked": store.bookings(operator.org_id)}


@router.post("/appointments/book", dependencies=[Depends(require_demo_key)])
def book_appointment(body: BookIn):
    org = demo._org()  # the demo org — same calendar the chat path books against
    store = get_appointment_store()
    doctor = {"name": body.doctor_name, "phone": body.doctor_phone} if body.doctor_phone else None
    if not store.book(org, body.slot, body.phone, name=body.name, via=body.via, doctor=doctor):
        # Taken or invalid: hand the caller live alternatives so the voice agent can
        # re-offer without another round-trip.
        return JSONResponse(status_code=409, content={
            "ok": False, "reason": "slot_taken", "open": store.list_open(org, limit=6)})
    # Mirror into the demo threads (client confirmation + doctor notification), fire the
    # appointment_booked playbook (patient + doctor), and start the confirm sequence.
    demo.notify_booking(org, slot=body.slot, phone=body.phone, name=body.name, via=body.via,
                        doctor=doctor)
    return {"ok": True, "slot": body.slot}
