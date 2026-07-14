"""KB ingestion: chunk + embed vertical docs into the kb_chunk table.

Reads .md/.txt files from a docs directory, splits them into chunks, embeds each
chunk with the OpenAI embedder, and inserts kb_chunk rows for a vertical.

Usage:
    python -m scripts.ingest_kb --vertical education --docs-dir docs/kb/education

Requires DATABASE_URL + OPENAI_API_KEY in the environment (read via settings).
``chunk_text`` is a pure function and is unit-tested separately.
"""

from __future__ import annotations

import argparse
import asyncio
import re
from pathlib import Path

from app.rag.language import detect

_MAX_CHARS = 800


def chunk_text(text: str, max_chars: int = _MAX_CHARS) -> list[str]:
    """Split text into <=max_chars chunks on paragraph boundaries.

    Paragraphs longer than max_chars are hard-split. Pure; no I/O.
    """
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text or "") if p.strip()]
    chunks: list[str] = []
    buffer = ""
    for para in paragraphs:
        if len(para) > max_chars:
            if buffer:
                chunks.append(buffer)
                buffer = ""
            for i in range(0, len(para), max_chars):
                chunks.append(para[i : i + max_chars])
            continue
        if buffer and len(buffer) + len(para) + 2 > max_chars:
            chunks.append(buffer)
            buffer = para
        else:
            buffer = f"{buffer}\n\n{para}" if buffer else para
    if buffer:
        chunks.append(buffer)
    return chunks


def _title_of(chunk: str) -> str:
    first = chunk.strip().splitlines()[0] if chunk.strip() else ""
    return first.lstrip("# ").strip()[:120] or "untitled"


async def ingest(docs_dir: Path, vertical: str, *, org_id: str = "default", settings=None) -> int:
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from app.core.config import get_settings
    from app.db.models.kb_chunk import KBChunk
    from app.rag.llm_clients import OpenAIClient

    settings = settings or get_settings()
    embedder = OpenAIClient.from_settings(settings)
    engine = create_engine(settings.database_url)

    files = sorted([*docs_dir.glob("*.md"), *docs_dir.glob("*.txt")])
    if not files:
        print(f"No .md/.txt files in {docs_dir}")
        return 0

    written = 0
    with Session(engine) as session:
        for path in files:
            raw = path.read_text(encoding="utf-8")
            chunks = chunk_text(raw)
            if not chunks:
                continue
            embeddings = await embedder.embed(chunks)
            for idx, (content, embedding) in enumerate(zip(chunks, embeddings)):
                session.add(
                    KBChunk(
                        org_id=org_id,
                        vertical=vertical,
                        source=path.name,
                        source_uri=str(path),
                        chunk_index=idx,
                        title=_title_of(content),
                        content=content,
                        language=detect(content),
                        token_count=len(content.split()),
                        embedding=embedding,
                    )
                )
                written += 1
        session.commit()
    print(f"Ingested {written} chunks from {len(files)} file(s) into vertical '{vertical}'.")
    return written


def main() -> None:
    parser = argparse.ArgumentParser(description="Chunk + embed KB docs into kb_chunk.")
    parser.add_argument("--vertical", required=True, choices=["education", "bfsi"])
    parser.add_argument("--org-id", required=True, help="tenant the chunks belong to")
    parser.add_argument("--docs-dir", required=True, type=Path)
    args = parser.parse_args()
    asyncio.run(ingest(args.docs_dir, args.vertical, org_id=args.org_id))


if __name__ == "__main__":
    main()
