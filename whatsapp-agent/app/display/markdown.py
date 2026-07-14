"""Minimal, injection-safe markdown -> HTML renderer (no external deps).

Security model: every line is HTML-escaped FIRST, then a small set of markdown
patterns (headings, bold/italic/code, lists, links, paragraphs) is applied to the
ESCAPED text. Therefore any raw HTML or ``<script>`` in the source becomes inert
escaped text — it can never render or execute. Links are restricted to an allow-list
of safe URL schemes (``javascript:`` etc. are dropped to plain text).

Phase: 5.
"""

from __future__ import annotations

import html
import re

_SAFE_SCHEMES = ("http://", "https://", "mailto:")

_LINK = re.compile(r"\[([^\]]+)\]\(([^)]+)\)")
_BOLD = re.compile(r"\*\*([^*]+)\*\*")
_ITALIC = re.compile(r"\*([^*]+)\*")
_CODE = re.compile(r"`([^`]+)`")
_HEADING = re.compile(r"(#{1,6})\s+(.*)")
_LIST_ITEM = re.compile(r"\s*[-*]\s+(.*)")


def _inline(escaped: str) -> str:
    """Apply inline markdown to already-escaped text."""

    def link(match: re.Match) -> str:
        label, url = match.group(1), match.group(2).strip()
        if url.lower().startswith(_SAFE_SCHEMES):
            return f'<a href="{url}" rel="nofollow noopener" target="_blank">{label}</a>'
        return label  # unsafe scheme -> drop the link, keep the text

    s = _CODE.sub(r"<code>\1</code>", escaped)
    s = _LINK.sub(link, s)
    s = _BOLD.sub(r"<strong>\1</strong>", s)
    s = _ITALIC.sub(r"<em>\1</em>", s)
    return s


def render_markdown(md: str | None) -> str:
    out: list[str] = []
    para: list[str] = []
    in_code = False
    in_list = False

    def flush_para() -> None:
        if para:
            out.append("<p>" + "<br>".join(_inline(html.escape(p, quote=True)) for p in para) + "</p>")
            para.clear()

    def close_list() -> None:
        nonlocal in_list
        if in_list:
            out.append("</ul>")
            in_list = False

    for line in (md or "").replace("\r\n", "\n").split("\n"):
        stripped = line.strip()
        if stripped.startswith("```"):
            flush_para()
            close_list()
            out.append("</code></pre>" if in_code else "<pre><code>")
            in_code = not in_code
            continue
        if in_code:
            out.append(html.escape(line, quote=True))
            continue

        heading = _HEADING.match(line)
        if heading:
            flush_para()
            close_list()
            level = len(heading.group(1))
            out.append(f"<h{level}>{_inline(html.escape(heading.group(2), quote=True))}</h{level}>")
            continue

        item = _LIST_ITEM.match(line)
        if item:
            flush_para()
            if not in_list:
                out.append("<ul>")
                in_list = True
            out.append(f"<li>{_inline(html.escape(item.group(1), quote=True))}</li>")
            continue

        if not stripped:
            flush_para()
            close_list()
            continue
        para.append(line)

    flush_para()
    close_list()
    if in_code:
        out.append("</code></pre>")
    return "\n".join(out)


_CSS = """
:root{--purple:#6E56CF;--navy:#1D2A7A;--gold:#D4A017;--bg:#F7F8FC;--text:#1b1f33;--muted:#6b7290;--border:#e6e8f0}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);font-family:'Inter',system-ui,sans-serif;-webkit-font-smoothing:antialiased}
.page{max-width:760px;margin:0 auto;padding:48px 22px}
.page-title{font-family:'Instrument Serif',Georgia,serif;font-weight:400;font-size:40px;color:var(--navy);margin:0 0 18px}
.content{background:#fff;border:1px solid var(--border);border-radius:16px;padding:28px 30px;box-shadow:0 12px 40px rgba(29,42,122,.06)}
.content h1,.content h2,.content h3{font-family:'Instrument Serif',Georgia,serif;font-weight:400;color:var(--navy);margin:18px 0 8px}
.content a{color:var(--purple);font-weight:600}
.content code{background:#eef0f7;padding:1px 6px;border-radius:6px;font-size:.92em}
.content pre{background:#1d2a7a;color:#eef0ff;padding:14px;border-radius:10px;overflow:auto}
.content ul{padding-left:20px}
footer{margin-top:22px;text-align:center;color:var(--muted);font-size:13px}
footer strong{color:var(--gold)}
"""


def render_page(title: str | None, body_html: str) -> str:
    safe_title = html.escape(title or "", quote=True)
    return (
        "<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\">"
        "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
        f"<title>{safe_title}</title>"
        "<link rel=\"preconnect\" href=\"https://fonts.googleapis.com\">"
        "<link rel=\"preconnect\" href=\"https://fonts.gstatic.com\" crossorigin>"
        "<link href=\"https://fonts.googleapis.com/css2?family=Instrument+Serif&family=Inter:wght@400;500;600&display=swap\" rel=\"stylesheet\">"
        f"<style>{_CSS}</style></head><body><main class=\"page\">"
        f"<h1 class=\"page-title\">{safe_title}</h1>"
        f"<div class=\"content\">{body_html}</div>"
        "<footer>Powered by <strong>artintele</strong></footer>"
        "</main></body></html>"
    )
