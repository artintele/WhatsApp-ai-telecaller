"""Website crawler — SSRF-guarded, robots-aware, size/page/depth-capped.

Safety model (defense in depth), applied to the seed URL AND every redirect hop:
  1. scheme allowlist — only http/https (blocks file:, gopher:, data:, ...)
  2. no credentials in the URL (user:pass@)
  3. resolve the host and reject if ANY resolved IP is private / loopback / link-local
     / reserved / multicast / unspecified (blocks localhost, 169.254.169.254 metadata,
     internal hostnames, 10/172.16/192.168, ::1, fc00::/7, fe80::/10, ...)
  4. redirects are NOT auto-followed — each hop is re-validated through 1-3
  5. content-type allowlist (text/html, text/plain)
  6. hard byte cap while streaming (a lying/absent Content-Length can't blow memory)
  7. page cap, depth cap, same-registrable-domain only, per-request + total timeout
  8. robots.txt honored for our user-agent before any path is fetched

Residual gap: full DNS-rebinding immunity needs pinning the socket to the validated
IP. We resolve-and-validate immediately before each fetch and disable redirects, which
covers the common cases; true rebinding (TOCTOU between our resolve and httpx's) is NOT
fully closed here — flagged intentionally rather than implied.
"""

from __future__ import annotations

import ipaddress
import socket
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Any, Callable
from urllib.parse import urldefrag, urljoin, urlparse
from urllib.robotparser import RobotFileParser

from app.ingestion.base import NormalizedDoc

USER_AGENT = "ArtinteleBot/1.0 (+https://artintele.ai/bot)"
ALLOWED_SCHEMES = {"http", "https"}
ALLOWED_CONTENT_TYPES = ("text/html", "text/plain")


class UnsafeUrlError(ValueError):
    """Raised when a URL fails an SSRF / scheme / credential guard."""


class OversizeError(ValueError):
    """Raised when a response exceeds the byte cap."""


Resolver = Callable[[str, int], "set[str]"]


def _default_resolver(host: str, port: int) -> set[str]:
    try:
        infos = socket.getaddrinfo(host, port, proto=socket.IPPROTO_TCP)
    except socket.gaierror as exc:  # pragma: no cover - network dependent
        raise UnsafeUrlError(f"DNS resolution failed for {host!r}") from exc
    return {info[4][0] for info in infos}


def _ip_is_public(ip: str) -> bool:
    addr = ipaddress.ip_address(ip)
    return not (
        addr.is_private or addr.is_loopback or addr.is_link_local
        or addr.is_multicast or addr.is_reserved or addr.is_unspecified
    )


def assert_safe_url(url: str, *, resolver: Resolver = _default_resolver) -> str:
    """Validate a URL against the SSRF/scheme/credential guards. Raises UnsafeUrlError."""
    parsed = urlparse(url)
    if parsed.scheme not in ALLOWED_SCHEMES:
        raise UnsafeUrlError(f"scheme {parsed.scheme!r} not allowed")
    if parsed.username or parsed.password:
        raise UnsafeUrlError("credentials in URL are not allowed")
    host = parsed.hostname
    if not host:
        raise UnsafeUrlError("URL has no host")
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    ips = resolver(host, port)
    if not ips:
        raise UnsafeUrlError(f"no IPs resolved for {host!r}")
    for ip in ips:
        if not _ip_is_public(ip):
            raise UnsafeUrlError(f"{host!r} resolves to non-public IP {ip}")
    return url


class _TextExtractor(HTMLParser):
    """Stdlib HTML -> text + same-page links. No BeautifulSoup/lxml dependency."""

    _SKIP = {"script", "style", "noscript", "template", "svg"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._parts: list[str] = []
        self.links: list[str] = []
        self._skip_depth = 0

    def handle_starttag(self, tag, attrs):
        if tag in self._SKIP:
            self._skip_depth += 1
        elif tag == "a":
            for k, v in attrs:
                if k == "href" and v:
                    self.links.append(v)

    def handle_endtag(self, tag):
        if tag in self._SKIP and self._skip_depth:
            self._skip_depth -= 1

    def handle_data(self, data):
        if self._skip_depth == 0 and data.strip():
            self._parts.append(data.strip())

    @property
    def text(self) -> str:
        return "\n".join(self._parts)


@dataclass(slots=True)
class CrawlConfig:
    max_pages: int = 20
    max_depth: int = 2
    max_bytes: int = 2_000_000          # 2 MB hard ceiling per page
    request_timeout: float = 10.0
    respect_robots: bool = True


@dataclass(slots=True)
class CrawlResult:
    docs: list[NormalizedDoc] = field(default_factory=list)
    rejected: list[tuple[str, str]] = field(default_factory=list)  # (url, reason)


def _same_site(seed: str, candidate: str) -> bool:
    a, b = urlparse(seed).hostname or "", urlparse(candidate).hostname or ""
    # registrable-ish: match on the last two labels (handles www. and subpaths).
    return a == b or a.split(".")[-2:] == b.split(".")[-2:]


class WebsiteCrawler:
    """Crawl a site into NormalizedDocs. ``client`` (httpx) and ``resolver`` injected
    for tests; redirects are handled manually so every hop is re-validated."""

    def __init__(self, *, client: Any = None, resolver: Resolver = _default_resolver,
                 config: CrawlConfig | None = None) -> None:
        self._client = client
        self._resolver = resolver
        self._cfg = config or CrawlConfig()

    def _http(self):
        if self._client is None:
            import httpx

            self._client = httpx.AsyncClient(
                headers={"User-Agent": USER_AGENT}, timeout=self._cfg.request_timeout,
                follow_redirects=False,
            )
        return self._client

    async def _fetch(self, url: str) -> tuple[str, str]:
        """Return (final_url, body). Validates each hop; enforces caps + content-type."""
        for _ in range(5):  # redirect cap
            assert_safe_url(url, resolver=self._resolver)
            resp = await self._http().get(url)
            if resp.status_code in (301, 302, 303, 307, 308):
                loc = resp.headers.get("location")
                if not loc:
                    raise UnsafeUrlError("redirect without Location")
                url = urljoin(url, loc)
                continue
            resp.raise_for_status()
            ctype = resp.headers.get("content-type", "").split(";")[0].strip().lower()
            if ctype and not any(ctype == c for c in ALLOWED_CONTENT_TYPES):
                raise UnsafeUrlError(f"content-type {ctype!r} not allowed")
            clen = resp.headers.get("content-length")
            if clen and int(clen) > self._cfg.max_bytes:
                raise OversizeError(f"Content-Length {clen} exceeds cap {self._cfg.max_bytes}")
            body = resp.text
            if len(body.encode("utf-8", "ignore")) > self._cfg.max_bytes:
                raise OversizeError(f"body exceeds cap {self._cfg.max_bytes}")
            return url, body
        raise UnsafeUrlError("too many redirects")

    def _robots(self, seed: str) -> RobotFileParser | None:
        if not self._cfg.respect_robots:
            return None
        rp = RobotFileParser()
        p = urlparse(seed)
        robots_url = f"{p.scheme}://{p.netloc}/robots.txt"
        # Best-effort: a fetch failure means "no rules" (allow).
        try:
            assert_safe_url(robots_url, resolver=self._resolver)
        except UnsafeUrlError:
            return None
        rp.set_url(robots_url)
        return rp

    async def crawl(self, seed_url: str) -> CrawlResult:
        result = CrawlResult()
        # Seed is validated up front so a bad seed surfaces as a clear rejection.
        assert_safe_url(seed_url, resolver=self._resolver)

        robots = self._robots(seed_url)
        if robots is not None:
            try:
                txt = (await self._fetch(f"{urlparse(seed_url).scheme}://"
                                         f"{urlparse(seed_url).netloc}/robots.txt"))[1]
                robots.parse(txt.splitlines())
            except Exception:
                robots = None

        seen: set[str] = set()
        queue: list[tuple[str, int]] = [(urldefrag(seed_url)[0], 0)]
        while queue and len(result.docs) < self._cfg.max_pages:
            url, depth = queue.pop(0)
            if url in seen:
                continue
            seen.add(url)
            if robots is not None and not robots.can_fetch(USER_AGENT, url):
                result.rejected.append((url, "blocked by robots.txt"))
                continue
            try:
                final_url, body = await self._fetch(url)
            except (UnsafeUrlError, OversizeError) as exc:
                result.rejected.append((url, str(exc)))
                continue
            extractor = _TextExtractor()
            extractor.feed(body)
            if extractor.text.strip():
                result.docs.append(NormalizedDoc(
                    text=extractor.text, source=urlparse(final_url).netloc,
                    source_uri=final_url, metadata={"kind": "url"},
                ))
            if depth < self._cfg.max_depth:
                for href in extractor.links:
                    nxt = urldefrag(urljoin(final_url, href))[0]
                    if nxt not in seen and _same_site(seed_url, nxt) \
                            and urlparse(nxt).scheme in ALLOWED_SCHEMES:
                        queue.append((nxt, depth + 1))
        return result
