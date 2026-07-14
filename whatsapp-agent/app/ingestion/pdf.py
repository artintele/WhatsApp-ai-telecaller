"""PDF text extraction behind a Protocol. Real impl uses pypdf (lazy import);
MOCK returns canned text for deterministic tests. Enforces a byte cap."""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from app.ingestion.base import NormalizedDoc
from app.ingestion.website import OversizeError

MAX_PDF_BYTES = 10_000_000  # 10 MB


@runtime_checkable
class PdfExtractor(Protocol):
    def extract(self, *, data: bytes, filename: str) -> NormalizedDoc: ...


def _guard_size(data: bytes) -> None:
    if len(data) > MAX_PDF_BYTES:
        raise OversizeError(f"PDF {len(data)} bytes exceeds cap {MAX_PDF_BYTES}")


class PyPdfExtractor:
    """Production extractor over pypdf (imported lazily so the dep is optional)."""

    def extract(self, *, data: bytes, filename: str) -> NormalizedDoc:
        _guard_size(data)
        import io

        from pypdf import PdfReader  # lazy: optional dependency

        reader = PdfReader(io.BytesIO(data))
        text = "\n\n".join((page.extract_text() or "") for page in reader.pages)
        return NormalizedDoc(text=text, source=filename, source_uri=filename,
                             metadata={"kind": "pdf", "pages": len(reader.pages)})


class MockPdfExtractor:
    """Deterministic test double (no pypdf, no file I/O)."""

    def __init__(self, text: str = "Mock PDF: our refund policy is 7 days.") -> None:
        self._text = text

    def extract(self, *, data: bytes, filename: str) -> NormalizedDoc:
        _guard_size(data)
        return NormalizedDoc(text=self._text, source=filename, source_uri=filename,
                             metadata={"kind": "pdf"})
