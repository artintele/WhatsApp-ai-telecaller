"""Shared vertical-config shape + resolver.

Phase: 1/2.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(slots=True)
class VerticalConfig:
    name: str
    # When True (e.g. BFSI / RBI), the agent must identify itself as automated up front.
    requires_caller_identification: bool = False
    caller_identification_line: str = ""


def get_vertical_config(name: str) -> VerticalConfig:
    if name == "bfsi":
        from app.verticals.bfsi.config import CONFIG

        return CONFIG
    from app.verticals.education.config import CONFIG

    return CONFIG
