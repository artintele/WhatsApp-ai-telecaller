"""IngestionService — orchestrates each source type into kb_chunk with per-source status.

Org-scoped: every write is tagged with the caller's org_id and read back only by that
org via knowledge_fetch. Connectors are injected (real or MOCK) so the service is
transport-agnostic and testable offline.
"""

from __future__ import annotations

from typing import Any

from app.ingestion.base import IngestStatus, NormalizedDoc, SourceRecord
from app.ingestion.website import OversizeError, UnsafeUrlError


class IngestionService:
    def __init__(self, *, writer: Any, crawler: Any | None = None,
                 pdf_extractor: Any | None = None, image_reader: Any | None = None,
                 vertical: str = "general") -> None:
        self._writer = writer
        self._crawler = crawler
        self._pdf = pdf_extractor
        self._image = image_reader
        self._vertical = vertical
        self._sources: dict[str, list[SourceRecord]] = {}
        self._counter = 0

    # --- status tracking -----------------------------------------------------

    def sources(self, org_id: str) -> list[SourceRecord]:
        return list(self._sources.get(org_id, []))

    def delete_source(self, org_id: str, source_id: str) -> bool:
        rows = self._sources.get(org_id, [])
        for i, rec in enumerate(rows):
            if rec.id == source_id:
                rows.pop(i)
                return True
        return False

    def _new_record(self, org_id: str, kind: str, label: str) -> SourceRecord:
        self._counter += 1
        rec = SourceRecord(id=f"src-{self._counter:06d}", org_id=org_id, kind=kind, label=label)
        self._sources.setdefault(org_id, []).append(rec)
        return rec

    async def _ingest_doc(self, org_id: str, rec: SourceRecord, doc: NormalizedDoc) -> SourceRecord:
        res = await self._writer.write(org_id=org_id, doc=doc, vertical=self._vertical)
        rec.chunks = res.written
        rec.status = IngestStatus.EMBEDDED
        rec.detail = f"{res.written} chunk(s), {res.skipped} deduped"
        return rec

    # --- per-source entry points --------------------------------------------

    async def ingest_text(self, *, org_id: str, label: str, text: str) -> SourceRecord:
        rec = self._new_record(org_id, "text", label)
        rec.status = IngestStatus.FETCHING
        doc = NormalizedDoc(text=text, source=label, source_uri=None, metadata={"kind": "text"})
        return await self._ingest_doc(org_id, rec, doc)

    async def ingest_url(self, *, org_id: str, url: str) -> SourceRecord:
        rec = self._new_record(org_id, "url", url)
        rec.status = IngestStatus.FETCHING
        try:
            crawl = await self._crawler.crawl(url)
        except (UnsafeUrlError, OversizeError) as exc:
            rec.status = IngestStatus.REJECTED
            rec.detail = str(exc)
            return rec
        if not crawl.docs:
            rec.status = IngestStatus.FAILED
            rec.detail = "; ".join(f"{u}: {r}" for u, r in crawl.rejected) or "no content"
            return rec
        total = 0
        for doc in crawl.docs:
            res = await self._writer.write(org_id=org_id, doc=doc, vertical=self._vertical)
            total += res.written
        rec.chunks = total
        rec.status = IngestStatus.EMBEDDED
        rec.detail = f"{len(crawl.docs)} page(s), {total} chunk(s)"
        if crawl.rejected:
            rec.detail += f"; {len(crawl.rejected)} rejected"
        return rec

    async def ingest_pdf(self, *, org_id: str, filename: str, data: bytes) -> SourceRecord:
        rec = self._new_record(org_id, "pdf", filename)
        rec.status = IngestStatus.FETCHING
        try:
            doc = self._pdf.extract(data=data, filename=filename)
        except OversizeError as exc:
            rec.status = IngestStatus.REJECTED
            rec.detail = str(exc)
            return rec
        return await self._ingest_doc(org_id, rec, doc)

    async def ingest_image(self, *, org_id: str, filename: str, data: bytes,
                           media_type: str = "image/png") -> SourceRecord:
        rec = self._new_record(org_id, "image", filename)
        rec.status = IngestStatus.FETCHING
        try:
            doc = await self._image.read(data=data, filename=filename, media_type=media_type)
        except OversizeError as exc:
            rec.status = IngestStatus.REJECTED
            rec.detail = str(exc)
            return rec
        return await self._ingest_doc(org_id, rec, doc)
