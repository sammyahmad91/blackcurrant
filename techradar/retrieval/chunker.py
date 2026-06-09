"""Document chunking for vector indexing."""

from __future__ import annotations

from techradar.config import load_settings
from techradar.models.document import Chunk, Document, StorageMode
from techradar.utils.text import chunk_text, count_tokens


def document_to_chunks(doc: Document) -> list[Chunk]:
    """Convert a document into chunks inheriting bucket metadata."""
    settings = load_settings()
    text = _extract_indexable_text(doc)
    if not text:
        return []

    chunks_text = chunk_text(
        text,
        max_tokens=settings.chunking.max_tokens,
        overlap_tokens=settings.chunking.overlap_tokens,
        encoding_name=settings.chunking.encoding,
    )

    chunks = []
    for i, chunk_str in enumerate(chunks_text):
        chunks.append(
            Chunk(
                document_id=doc.id,
                chunk_index=i,
                text=chunk_str,
                token_count=count_tokens(chunk_str, settings.chunking.encoding),
                kb_bucket=doc.kb_bucket,
                source=doc.source,
                document_type=doc.document_type,
                publication_date=doc.publication_date,
                is_stale=doc.is_stale,
                title=doc.title,
                canonical_url=doc.canonical_url,
                arxiv_id=doc.arxiv_id,
                doi=doc.doi,
            )
        )
    return chunks


def _extract_indexable_text(doc: Document) -> str:
    if doc.storage_mode == StorageMode.LINK_ONLY:
        return f"{doc.title}\n{doc.abstract or ''}"
    if doc.storage_mode == StorageMode.ABSTRACT_ONLY:
        parts = [doc.title]
        if doc.abstract:
            parts.append(doc.abstract)
        return "\n\n".join(parts)
    parts = [doc.title]
    if doc.abstract:
        parts.append(doc.abstract)
    if doc.full_text:
        parts.append(doc.full_text)
    return "\n\n".join(parts)
