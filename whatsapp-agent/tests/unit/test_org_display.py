"""Tests for the org display renderer + store: injection-safe markdown."""

from __future__ import annotations

from app.display.markdown import render_markdown, render_page
from app.display.store import InMemoryOrgPageStore

MALICIOUS = (
    "# Offers\n\n"
    "<script>alert('xss')</script>\n\n"
    "<img src=x onerror=alert(1)>\n\n"
    "[click me](javascript:alert(2))\n\n"
    "Normal **bold** text and a [safe link](https://artintele.ai)."
)


def test_scripts_and_unsafe_html_are_neutralized():
    out = render_markdown(MALICIOUS)
    assert "<script" not in out                     # no executable script tag
    assert "<img" not in out                        # raw img tag neutralized
    assert "javascript:" not in out                 # unsafe link scheme dropped
    assert "&lt;script&gt;" in out                  # present only as inert escaped text


def test_safe_formatting_and_links_render():
    out = render_markdown(MALICIOUS)
    assert "<strong>bold</strong>" in out
    assert '<a href="https://artintele.ai"' in out and 'rel="nofollow noopener"' in out
    assert "<h1>Offers</h1>" in out


def test_full_page_is_styled_and_safe():
    page = render_page("Title <script>", render_markdown("<script>bad()</script>"))
    assert "#6E56CF" in page and "Instrument Serif" in page  # artintele palette + font
    assert "<script>bad()" not in page                       # body script neutralized
    assert "Title &lt;script&gt;" in page                    # title escaped


def test_store_caches_and_respects_publish_flag():
    store = InMemoryOrgPageStore()
    store.upsert(org_id="o1", slug="s1", title="T", markdown="# Hi")
    first = store.rendered("s1")
    assert first is not None and store.rendered("s1") is first  # cached instance
    store.upsert(org_id="o1", slug="s1", title="T", markdown="# Updated")  # invalidates cache
    assert "Updated" in store.rendered("s1")
    store.upsert(org_id="o2", slug="hidden", title="T", markdown="x", is_published=False)
    assert store.rendered("hidden") is None
