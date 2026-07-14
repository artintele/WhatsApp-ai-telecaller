"""Allow/block lists for IPs and identifiers.

Phase: 5.
"""

from __future__ import annotations

from typing import Iterable


def parse_csv(value: str | None) -> set[str]:
    return {part.strip() for part in (value or "").split(",") if part.strip()}


class AllowBlockList:
    def __init__(self, *, blocked: Iterable[str] = (), allowed: Iterable[str] = ()) -> None:
        self.blocked = set(blocked)
        self.allowed = set(allowed)

    def is_allowed(self, value: str | None) -> bool:
        return value in self.allowed

    def is_blocked(self, value: str | None) -> bool:
        return value in self.blocked

    def block(self, value: str) -> None:
        self.blocked.add(value)

    def allow(self, value: str) -> None:
        self.allowed.add(value)
