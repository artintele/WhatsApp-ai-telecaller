"""Provider-agnostic client for the separate AI voice-agent repo (WA -> Voice).

The automation engine's actions (``place_call`` / ``request_callback``) call this.
Methods are sync to match the engine's sync dispatch. The MOCK records requests in
memory so tests and triggers can assert without any network call; the HTTP impl is a
thin seam the real voice repo's API fills (kept model-agnostic — no Gemini/Sarvam
coupling here).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol, runtime_checkable

# Why the WhatsApp side is asking for a call (drives the voice repo's script choice).
CALL_PURPOSES = (
    "sales_demo", "education_enquiry", "appointment_confirm", "support_callback", "nurture",
)


@dataclass(slots=True)
class CallRequest:
    request_id: str
    org_id: str
    phone: str
    purpose: str
    context: dict = field(default_factory=dict)   # {contact_id, conversation_id, summary, vertical, fields}
    callback_url: str | None = None               # where the voice repo posts call.completed


@dataclass(slots=True)
class CallbackRequest:
    request_id: str
    org_id: str
    phone: str
    preferred_time: str | None = None
    context: dict = field(default_factory=dict)


@runtime_checkable
class VoiceAgent(Protocol):
    """The contract the voice repo implements on its side; we only call it."""

    def place_call(self, req: CallRequest) -> dict: ...
    def request_callback(self, req: CallbackRequest) -> dict: ...


class MockVoiceAgent:
    """In-memory stand-in for the voice repo. Records every request so tests and the
    Smart-Triggers actions can assert what would have happened. Never hits the network."""

    def __init__(self) -> None:
        self.placed_calls: list[CallRequest] = []
        self.callbacks: list[CallbackRequest] = []
        self._seq = 0

    def place_call(self, req: CallRequest) -> dict:
        self._seq += 1
        self.placed_calls.append(req)
        return {"accepted": True, "call_id": f"mock-call-{self._seq}", "status": "queued"}

    def request_callback(self, req: CallbackRequest) -> dict:
        self._seq += 1
        self.callbacks.append(req)
        return {"accepted": True, "callback_id": f"mock-cb-{self._seq}",
                "scheduled_for": req.preferred_time}


class HttpVoiceAgent:
    """Real client: POSTs to the voice repo's API with a bearer token. Implemented
    lazily (httpx) only when ``VOICE_PROVIDER=http``; left thin until the repo is wired."""

    def __init__(self, base_url: str, api_key: str) -> None:
        self._base = base_url.rstrip("/")
        self._key = api_key

    def _post(self, path: str, payload: dict) -> dict:
        import httpx  # local import so the mock path needs no httpx at runtime

        resp = httpx.post(f"{self._base}{path}", json=payload,
                          headers={"Authorization": f"Bearer {self._key}"}, timeout=10.0)
        resp.raise_for_status()
        return resp.json()

    def place_call(self, req: CallRequest) -> dict:
        return self._post("/calls", {
            "request_id": req.request_id, "org_id": req.org_id, "phone": req.phone,
            "purpose": req.purpose, "context": req.context, "callback_url": req.callback_url,
        })

    def request_callback(self, req: CallbackRequest) -> dict:
        return self._post("/callbacks", {
            "request_id": req.request_id, "org_id": req.org_id, "phone": req.phone,
            "preferred_time": req.preferred_time, "context": req.context,
        })
