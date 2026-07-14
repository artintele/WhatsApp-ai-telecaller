"""Provider-agnostic calendar interface (Google Calendar first) + MOCK.

The agent depends only on the ``CalendarProvider`` Protocol, so production uses
``GoogleCalendarProvider`` and local/dev uses ``MockCalendarProvider``. Google
auth (service-account JSON -> OAuth2 access token) is minted at deploy time and
injected as ``access_token`` / ``token_provider`` — no secret is read here.

Phase: 1.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Callable, Protocol


@dataclass(slots=True)
class CalendarEvent:
    id: str
    start: datetime
    end: datetime
    summary: str
    attendee: str | None = None
    location: str | None = None
    status: str = "confirmed"


class CalendarProvider(Protocol):
    async def create_event(
        self, *, start: datetime, end: datetime, summary: str,
        attendee: str | None = None, location: str | None = None,
    ) -> CalendarEvent: ...

    async def update_event(
        self, event_id: str, *, start: datetime | None = None,
        end: datetime | None = None, summary: str | None = None,
    ) -> CalendarEvent: ...

    async def cancel_event(self, event_id: str) -> None: ...

    async def get_event(self, event_id: str) -> CalendarEvent | None: ...


class MockCalendarProvider:
    """In-memory calendar for dev/tests. Deterministic event ids."""

    def __init__(self) -> None:
        self.events: dict[str, CalendarEvent] = {}
        self._counter = 0

    def _next_id(self) -> str:
        self._counter += 1
        return f"evt-{self._counter}"

    async def create_event(self, *, start, end, summary, attendee=None, location=None) -> CalendarEvent:
        event = CalendarEvent(self._next_id(), start, end, summary, attendee, location)
        self.events[event.id] = event
        return event

    async def update_event(self, event_id, *, start=None, end=None, summary=None) -> CalendarEvent:
        event = self.events[event_id]
        if start is not None:
            event.start = start
        if end is not None:
            event.end = end
        if summary is not None:
            event.summary = summary
        return event

    async def cancel_event(self, event_id) -> None:
        event = self.events.get(event_id)
        if event is not None:
            event.status = "cancelled"

    async def get_event(self, event_id) -> CalendarEvent | None:
        return self.events.get(event_id)


class GoogleCalendarProvider:
    """Google Calendar v3 over httpx. Transport only.

    ``token_provider`` returns a fresh OAuth2 access token (minted from the
    service-account JSON at deploy); nothing here reads credentials.
    """

    BASE = "https://www.googleapis.com/calendar/v3"

    def __init__(self, *, calendar_id: str, token_provider: Callable[[], str], client: Any | None = None):
        self._calendar_id = calendar_id
        self._token_provider = token_provider
        self._client = client

    def _http(self):
        import httpx

        if self._client is None:
            self._client = httpx.AsyncClient(base_url=self.BASE, timeout=30.0)
        return self._client

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._token_provider()}"}

    @staticmethod
    def _to_event(data: dict) -> CalendarEvent:
        return CalendarEvent(
            id=data["id"],
            start=datetime.fromisoformat(data["start"]["dateTime"]),
            end=datetime.fromisoformat(data["end"]["dateTime"]),
            summary=data.get("summary", ""),
            status=data.get("status", "confirmed"),
        )

    async def create_event(self, *, start, end, summary, attendee=None, location=None) -> CalendarEvent:
        body: dict[str, Any] = {
            "summary": summary,
            "start": {"dateTime": start.isoformat()},
            "end": {"dateTime": end.isoformat()},
        }
        if attendee:
            body["attendees"] = [{"email": attendee}]
        if location:
            body["location"] = location
        resp = await self._http().post(
            f"/calendars/{self._calendar_id}/events", json=body, headers=self._headers()
        )
        resp.raise_for_status()
        return self._to_event(resp.json())

    async def update_event(self, event_id, *, start=None, end=None, summary=None) -> CalendarEvent:
        body: dict[str, Any] = {}
        if start is not None:
            body["start"] = {"dateTime": start.isoformat()}
        if end is not None:
            body["end"] = {"dateTime": end.isoformat()}
        if summary is not None:
            body["summary"] = summary
        resp = await self._http().patch(
            f"/calendars/{self._calendar_id}/events/{event_id}", json=body, headers=self._headers()
        )
        resp.raise_for_status()
        return self._to_event(resp.json())

    async def cancel_event(self, event_id) -> None:
        resp = await self._http().delete(
            f"/calendars/{self._calendar_id}/events/{event_id}", headers=self._headers()
        )
        if resp.status_code not in (200, 204, 410):
            resp.raise_for_status()

    async def get_event(self, event_id) -> CalendarEvent | None:
        resp = await self._http().get(
            f"/calendars/{self._calendar_id}/events/{event_id}", headers=self._headers()
        )
        if resp.status_code == 404:
            return None
        resp.raise_for_status()
        return self._to_event(resp.json())


class RestCalendarProvider:
    """Generic REST scheduling adapter for the vertical back-ends (LMS / HMIS).

    Education books into an LMS, BFSI into an HMIS. Both expose appointment CRUD over
    HTTP; this adapter maps CalendarEvent <-> a neutral JSON shape. Field paths are
    institution-specific — pass ``events_path`` (and adapt ``_to_event`` per deployment).
    Transport only; the access token is injected (no secret read here).
    """

    def __init__(self, *, base_url: str, token_provider: Callable[[], str], system: str,
                 events_path: str = "/appointments", client: Any | None = None):
        self._base_url = base_url.rstrip("/")
        self._token_provider = token_provider
        self.system = system
        self._path = events_path
        self._client = client

    def _http(self):
        import httpx

        if self._client is None:
            self._client = httpx.AsyncClient(base_url=self._base_url, timeout=30.0)
        return self._client

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._token_provider()}"}

    @staticmethod
    def _to_event(data: dict) -> CalendarEvent:
        return CalendarEvent(
            id=str(data["id"]),
            start=datetime.fromisoformat(data["start"]),
            end=datetime.fromisoformat(data["end"]),
            summary=data.get("summary", ""),
            attendee=data.get("attendee"),
            status=data.get("status", "confirmed"),
        )

    @staticmethod
    def _body(*, start=None, end=None, summary=None, attendee=None, location=None) -> dict:
        body: dict[str, Any] = {}
        if start is not None:
            body["start"] = start.isoformat()
        if end is not None:
            body["end"] = end.isoformat()
        if summary is not None:
            body["summary"] = summary
        if attendee is not None:
            body["attendee"] = attendee
        if location is not None:
            body["location"] = location
        return body

    async def create_event(self, *, start, end, summary, attendee=None, location=None) -> CalendarEvent:
        resp = await self._http().post(
            self._path, json=self._body(start=start, end=end, summary=summary,
                                        attendee=attendee, location=location),
            headers=self._headers(),
        )
        resp.raise_for_status()
        return self._to_event(resp.json())

    async def update_event(self, event_id, *, start=None, end=None, summary=None) -> CalendarEvent:
        resp = await self._http().patch(
            f"{self._path}/{event_id}", json=self._body(start=start, end=end, summary=summary),
            headers=self._headers(),
        )
        resp.raise_for_status()
        return self._to_event(resp.json())

    async def cancel_event(self, event_id) -> None:
        resp = await self._http().delete(f"{self._path}/{event_id}", headers=self._headers())
        if resp.status_code not in (200, 204, 404, 410):
            resp.raise_for_status()

    async def get_event(self, event_id) -> CalendarEvent | None:
        resp = await self._http().get(f"{self._path}/{event_id}", headers=self._headers())
        if resp.status_code == 404:
            return None
        resp.raise_for_status()
        return self._to_event(resp.json())


# Default scheduling provider per vertical.
PROVIDER_FOR_VERTICAL = {"education": "lms", "bfsi": "hmis"}


def provider_for_vertical(vertical: str) -> str:
    return PROVIDER_FOR_VERTICAL.get(vertical, "google")


def get_calendar_provider(name: str = "google", **kwargs: Any) -> CalendarProvider:
    if name == "mock":
        return MockCalendarProvider()
    if name == "google":
        return GoogleCalendarProvider(**kwargs)
    if name == "lms":  # education
        kwargs.setdefault("events_path", "/lms/v1/appointments")
        return RestCalendarProvider(system="lms", **kwargs)
    if name == "hmis":  # BFSI
        kwargs.setdefault("events_path", "/hmis/v1/appointments")
        return RestCalendarProvider(system="hmis", **kwargs)
    raise ValueError(f"Unknown calendar provider: {name!r}")
