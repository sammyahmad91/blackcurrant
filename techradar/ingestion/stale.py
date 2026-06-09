"""Stale document detection for regulatory lifecycles."""

from __future__ import annotations

from datetime import date

import httpx

from techradar.models.document import Document
from techradar.storage.qdrant_store import QdrantStore
from techradar.storage.sqlite_store import SQLiteStore
from techradar.utils.logging import get_logger

logger = get_logger(__name__)


class StaleDetector:
    def __init__(self, store: SQLiteStore, qdrant: QdrantStore | None = None):
        self.store = store
        self.qdrant = qdrant

    def mark_stale(self, doc_id: str, reason: str, superseded_by: str | None = None) -> None:
        """Flag a document stale in both the metadata store and the vector index.

        Keeping the index payload in sync lets retrieval exclude stale chunks with a
        native pre-filter instead of an after-the-fact metadata check.
        """
        self.store.mark_stale(doc_id, reason, superseded_by=superseded_by)
        if self.qdrant is not None:
            self.qdrant.set_stale_by_document_id(doc_id)

    def detect_superseded(self, new_doc: Document, existing_docs: list[Document]) -> None:
        for existing in existing_docs:
            if existing.id == new_doc.id:
                continue
            if self._same_family(existing, new_doc) and existing.version != new_doc.version:
                self.mark_stale(existing.id, "superseded", superseded_by=new_doc.id)
                logger.info("Marked superseded: %s -> %s", existing.id, new_doc.id)

    def _same_family(self, a: Document, b: Document) -> bool:
        if a.doi and b.doi and a.doi == b.doi:
            return True
        if a.arxiv_id and b.arxiv_id:
            return a.arxiv_id.split("v")[0] == b.arxiv_id.split("v")[0]
        if a.docket_number and b.docket_number and a.docket_number == b.docket_number:
            return True
        return a.canonical_url.split("#")[0].rstrip("/") == b.canonical_url.split("#")[0].rstrip("/")

    def detect_expired(self, today: date | None = None) -> int:
        """Flag documents whose declared effective period has ended."""
        today = today or date.today()
        count = 0
        for doc in self.store.find_expired(today):
            self.mark_stale(doc.id, "expired")
            logger.info("Marked expired: %s (effective_until=%s)", doc.id, doc.effective_until)
            count += 1
        return count

    def detect_deprecated_urls(self, sample_size: int = 50) -> int:
        docs = self.store.get_documents_for_indexing(exclude_stale=True, limit=sample_size)
        count = 0
        with httpx.Client(timeout=10, follow_redirects=True) as client:
            for doc in docs:
                try:
                    resp = client.head(doc.canonical_url)
                    if resp.status_code in (404, 410, 451):
                        self.mark_stale(doc.id, "deprecated")
                        count += 1
                except httpx.RequestError:
                    pass
        return count

    def run_full_check(self, check_urls: bool = True) -> dict[str, int]:
        return {
            "expired": self.detect_expired(),
            "deprecated": self.detect_deprecated_urls() if check_urls else 0,
        }
