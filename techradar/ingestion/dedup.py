"""Duplicate detection: idempotency via natural key, then DOI → Arxiv ID → title+abstract."""

from __future__ import annotations

from techradar.config import load_settings
from techradar.models.document import Document, DocumentCreate
from techradar.storage.sqlite_store import SQLiteStore
from techradar.utils.text import title_abstract_similarity


class DedupResult:
    def __init__(self, action: str, existing: Document | None = None, match_type: str | None = None):
        self.action = action
        self.existing = existing
        self.match_type = match_type


class Deduplicator:
    def __init__(self, store: SQLiteStore):
        self.store = store
        self.threshold = load_settings().ingestion.similarity_threshold

    def check(self, doc_create: DocumentCreate) -> DedupResult:
        doc_create.natural_key = doc_create.compute_natural_key()
        content_hash = doc_create.compute_content_hash(doc_create.content_for_hash())
        doc_create.content_hash = content_hash

        # Idempotency: same URL+version re-fetch
        by_key = self.store.find_by_natural_key(doc_create.natural_key)
        if by_key:
            return self._by_hash(doc_create, by_key, "natural_key")

        # Cross-source duplicates: DOI first, then ArXiv ID, then fuzzy title+abstract
        if doc_create.doi:
            existing = self.store.find_by_doi(doc_create.doi)
            if existing:
                return self._by_hash(doc_create, existing, "doi")

        if doc_create.arxiv_id:
            existing = self.store.find_by_arxiv_id(doc_create.arxiv_id)
            if existing:
                return self._by_hash(doc_create, existing, "arxiv_id")

        for candidate in self.store.find_similar_by_title_abstract(
            doc_create.title, doc_create.abstract or ""
        ):
            sim = title_abstract_similarity(
                doc_create.title, doc_create.abstract or "",
                candidate.title, candidate.abstract or "",
            )
            if sim >= self.threshold:
                return self._by_hash(doc_create, candidate, "title_abstract")

        return DedupResult(action="new")

    def _by_hash(self, doc_create: DocumentCreate, existing: Document, match_type: str) -> DedupResult:
        if doc_create.content_hash == existing.content_hash:
            return DedupResult(action="skipped", existing=existing, match_type=match_type)
        return DedupResult(action="updated", existing=existing, match_type=match_type)
