"""Deterministic text chunker — paragraph-aware windowing with overlap.

No external dependency. Splits on blank lines first (keeps semantic units together),
then packs paragraphs into ~``max_chars`` windows with a small overlap so a fact that
straddles a boundary still survives in one chunk.
"""

from __future__ import annotations

import re


def _normalize(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def chunk_text(text: str, *, max_chars: int = 800, overlap: int = 100) -> list[str]:
    text = _normalize(text)
    if not text:
        return []
    paragraphs = [p.strip() for p in text.split("\n\n") if p.strip()]

    chunks: list[str] = []
    buf = ""
    for para in paragraphs:
        # A single oversized paragraph is hard-split.
        while len(para) > max_chars:
            if buf:
                chunks.append(buf.strip())
                buf = ""
            chunks.append(para[:max_chars].strip())
            para = para[max_chars - overlap:]
        if len(buf) + len(para) + 2 <= max_chars:
            buf = f"{buf}\n\n{para}" if buf else para
        else:
            if buf:
                chunks.append(buf.strip())
            # carry an overlap tail from the previous buffer for continuity
            tail = buf[-overlap:] if buf and overlap else ""
            buf = f"{tail} {para}".strip() if tail else para
    if buf.strip():
        chunks.append(buf.strip())
    return [c for c in chunks if c]
