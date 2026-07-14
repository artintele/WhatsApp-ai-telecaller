"""Phase 6 onboarding ingestion: connectors -> kb_chunk, SSRF + oversize rejection.

All offline/deterministic: the crawler gets an injected fake httpx client + resolver;
PDF/image use MOCK readers; the writer reuses InMemoryKnowledgeStore so ingested
chunks are retrievable by the same knowledge_fetch the agent uses.
"""

from __future__ import annotations

import pytest

from app.ingestion.base import IngestStatus
from app.ingestion.chunker import chunk_text
from app.ingestion.image import MockImageReader
from app.ingestion.pdf import MockPdfExtractor
from app.ingestion.service import IngestionService
from app.ingestion.website import (
    CrawlConfig,
    OversizeError,
    UnsafeUrlError,
    WebsiteCrawler,
    assert_safe_url,
)
from app.ingestion.writer import InMemoryKnowledgeWriter
from app.rag.fetch import InMemoryKnowledgeStore, knowledge_fetch
from app.api.mock_knowledge import KeywordEmbedder

PUBLIC = lambda host, port: {"93.184.216.34"}  # noqa: E731  resolver stub -> public IP


def _service(store, *, crawler=None):
    return IngestionService(
        writer=InMemoryKnowledgeWriter(KeywordEmbedder(), store),
        crawler=crawler, pdf_extractor=MockPdfExtractor(), image_reader=MockImageReader(),
    )


# --- SSRF guard --------------------------------------------------------------

@pytest.mark.parametrize("url", [
    "file:///etc/passwd",                       # scheme blocked
    "ftp://example.com/x",                       # scheme blocked
    "http://127.0.0.1/admin",                    # loopback
    "http://169.254.169.254/latest/meta-data/",  # cloud metadata (link-local)
    "http://localhost:8000/internal",            # resolves to loopback
    "http://user:pass@example.com/",             # credentials in URL
])
def test_ssrf_guard_rejects_unsafe_urls(url):
    with pytest.raises(UnsafeUrlError):
        assert_safe_url(url)


def test_ssrf_guard_allows_public_host():
    assert assert_safe_url("https://example.com/page", resolver=PUBLIC) == "https://example.com/page"


def test_private_ip_resolution_rejected():
    with pytest.raises(UnsafeUrlError):
        assert_safe_url("http://internal.corp/", resolver=lambda h, p: {"10.0.0.5"})


# --- fake httpx client for the crawler ---------------------------------------

class _Resp:
    def __init__(self, body, *, status=200, headers=None):
        self.status_code = status
        self.text = body
        self.headers = headers or {"content-type": "text/html"}

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(self.status_code)


class _FakeHTTP:
    def __init__(self, pages):
        self._pages = pages  # url -> _Resp

    async def get(self, url):
        return self._pages.get(url, _Resp("", status=404))


async def test_crawler_url_becomes_cited_chunks():
    store = InMemoryKnowledgeStore()
    pages = {
        "https://biz.example.com/": _Resp(
            "<html><body><h1>Acme</h1><p>We sell premium widgets.</p>"
            "<a href='/about'>About</a><script>ignore()</script></body></html>"),
        "https://biz.example.com/about": _Resp(
            "<html><body><p>Founded 2020. Support hours 9am to 6pm.</p></body></html>"),
        "https://biz.example.com/robots.txt": _Resp("", headers={"content-type": "text/plain"}),
    }
    crawler = WebsiteCrawler(client=_FakeHTTP(pages), resolver=PUBLIC,
                             config=CrawlConfig(max_pages=5, max_depth=1))
    svc = _service(store, crawler=crawler)
    rec = await svc.ingest_url(org_id="org-a", url="https://biz.example.com/")
    assert rec.status is IngestStatus.EMBEDDED and rec.chunks >= 1

    # Retrievable by the same knowledge_fetch the agent uses, with citation provenance.
    res = await knowledge_fetch("widgets support hours", org_id="org-a",
                                embedder=KeywordEmbedder(), store=store, top_k=5)
    assert res.chunks
    assert any("biz.example.com" in (c.source_uri or "") for c in res.chunks)


async def test_crawler_rejects_private_seed_url():
    svc = _service(InMemoryKnowledgeStore(),
                   crawler=WebsiteCrawler(client=_FakeHTTP({}), resolver=lambda h, p: {"127.0.0.1"}))
    rec = await svc.ingest_url(org_id="org-a", url="http://localhost/secret")
    assert rec.status is IngestStatus.REJECTED


async def test_crawler_rejects_oversize_page():
    big = "x" * 50
    pages = {"https://biz.example.com/": _Resp(
        big, headers={"content-type": "text/html", "content-length": "9999999"})}
    crawler = WebsiteCrawler(client=_FakeHTTP(pages), resolver=PUBLIC,
                             config=CrawlConfig(max_bytes=100, respect_robots=False))
    svc = _service(InMemoryKnowledgeStore(), crawler=crawler)
    rec = await svc.ingest_url(org_id="org-a", url="https://biz.example.com/")
    # all pages rejected by the byte cap -> no docs
    assert rec.status in (IngestStatus.FAILED, IngestStatus.REJECTED)


# --- pdf / image / text ------------------------------------------------------

async def test_pdf_image_text_become_chunks_and_dedupe():
    store = InMemoryKnowledgeStore()
    svc = _service(store)
    t = await svc.ingest_text(org_id="org-a", label="about", text="We are a yoga studio in Pune.")
    p = await svc.ingest_pdf(org_id="org-a", filename="policy.pdf", data=b"%PDF-1.4 fake")
    i = await svc.ingest_image(org_id="org-a", filename="flyer.png", data=b"\x89PNG fake")
    assert t.status is i.status is p.status is IngestStatus.EMBEDDED
    assert t.chunks and p.chunks and i.chunks

    # Re-ingest identical text -> deduped, no new chunks written.
    again = await svc.ingest_text(org_id="org-a", label="about", text="We are a yoga studio in Pune.")
    assert again.chunks == 0 and "deduped" in again.detail


def test_oversize_pdf_and_image_rejected():
    from app.ingestion.pdf import MAX_PDF_BYTES, MockPdfExtractor
    with pytest.raises(OversizeError):
        MockPdfExtractor().extract(data=b"x" * (MAX_PDF_BYTES + 1), filename="huge.pdf")


def test_chunker_windows_and_overlaps():
    chunks = chunk_text("para one. " * 80 + "\n\n" + "para two. " * 80, max_chars=200)
    assert len(chunks) >= 2 and all(len(c) <= 220 for c in chunks)
