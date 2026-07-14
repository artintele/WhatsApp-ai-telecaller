"""Location sharing — turn a business_profile location into a WhatsApp location
message payload + a Google Maps link."""

from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import quote


@dataclass(slots=True)
class ResolvedLocation:
    label: str
    address: str | None
    latitude: float | None
    longitude: float | None
    maps_url: str

    def to_location_payload(self) -> dict | None:
        """The {latitude, longitude, name, address} dict for a native location send.
        Returns None when we only have an address (no coords) — caller sends text."""
        if self.latitude is None or self.longitude is None:
            return None
        return {"latitude": self.latitude, "longitude": self.longitude,
                "name": self.label, "address": self.address}


def maps_url(*, latitude: float | None = None, longitude: float | None = None,
             address: str | None = None) -> str:
    if latitude is not None and longitude is not None:
        return f"https://www.google.com/maps/search/?api=1&query={latitude},{longitude}"
    return f"https://www.google.com/maps/search/?api=1&query={quote(address or '')}"


def resolve_location(profile: dict, *, label: str | None = None) -> ResolvedLocation | None:
    """Pick a location from a business profile (by label, else the first)."""
    locations = (profile or {}).get("locations") or []
    if not locations:
        return None
    chosen = None
    if label:
        chosen = next((x for x in locations if x.get("label", "").lower() == label.lower()), None)
    chosen = chosen or locations[0]
    lat, lng = chosen.get("lat"), chosen.get("lng")
    return ResolvedLocation(
        label=chosen.get("label", "Our location"),
        address=chosen.get("address"),
        latitude=lat, longitude=lng,
        maps_url=chosen.get("maps_url") or maps_url(latitude=lat, longitude=lng,
                                                    address=chosen.get("address")),
    )


def location_text(loc: ResolvedLocation) -> str:
    parts = [f"📍 {loc.label}"]
    if loc.address:
        parts.append(loc.address)
    parts.append(f"Map: {loc.maps_url}")
    return "\n".join(parts)
