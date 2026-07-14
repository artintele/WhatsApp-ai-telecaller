"""Shared ingestion types: the normalized doc every connector returns, and status."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class IngestStatus(str, Enum):
    PENDING = "pending"
    FETCHING = "fetching"
    EMBEDDED = "embedded"
    FAILED = "failed"
    REJECTED = "rejected"   # blocked by a safety guard (SSRF, oversize, scheme, robots)


@dataclass(slots=True)
class NormalizedDoc:
    """Connector output: plain text + provenance, ready to chunk."""

    text: str
    source: str                 # human label, e.g. "brochure.pdf" or "biz.example.com"
    source_uri: str | None = None   # exact URL / file path for citations
    language: str | None = None
    metadata: dict = field(default_factory=dict)


@dataclass(slots=True)
class SourceRecord:
    """Per-source ingestion status surfaced to the operator console."""

    id: str
    org_id: str
    kind: str                   # text | url | pdf | image
    label: str
    status: IngestStatus = IngestStatus.PENDING
    chunks: int = 0
    detail: str = ""
