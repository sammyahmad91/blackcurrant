"""Ingestion pipeline orchestrator."""

from __future__ import annotations

import json
from datetime import date

from techradar.config import load_settings, load_source_config, resolve_path
from techradar.ingestion.arxiv import ArxivSource
from techradar.ingestion.dedup import Deduplicator
from techradar.ingestion.ferc import FERCSource
from techradar.ingestion.github import GitHubSource
from techradar.ingestion.osti import OSTISource
from techradar.ingestion.stale import StaleDetector
from techradar.models.document import Document, DocumentCreate, IngestionLogEntry, IngestionStats, StaleReport
from techradar.retrieval.chunker import document_to_chunks
from techradar.retrieval.embedder import Embedder
from techradar.storage.qdrant_store import QdrantStore
from techradar.storage.sqlite_store import SQLiteStore
from techradar.utils.logging import get_logger
from techradar.utils.time import now_utc

logger = get_logger(__name__)

SOURCE_REGISTRY = {
    "arxiv": ArxivSource,
    "ferc": FERCSource,
    "github": GitHubSource,
    "osti": OSTISource,
}


class IngestionPipeline:
    def __init__(
        self,
        sqlite_store: SQLiteStore | None = None,
        qdrant_store: QdrantStore | None = None,
        embedder: Embedder | None = None,
    ):
        self.settings = load_settings()
        self.sqlite = sqlite_store or SQLiteStore(resolve_path(self.settings.storage.sqlite_path))
        self._qdrant = qdrant_store
        self._embedder = embedder
        self._stale_detector: StaleDetector | None = None
        self.dedup = Deduplicator(self.sqlite)

    @property
    def qdrant(self) -> QdrantStore:
        if self._qdrant is None:
            self._qdrant = QdrantStore(
                resolve_path(self.settings.storage.qdrant_path),
                self.settings.storage.collection_name,
                self.settings.embeddings.dimension,
            )
        return self._qdrant

    @property
    def stale_detector(self) -> StaleDetector:
        if self._stale_detector is None:
            self._stale_detector = StaleDetector(self.sqlite)
        # Reuse the Qdrant store only if it is already open, so staleness propagates to
        # the index without forcing a connection on --no-index runs (Qdrant's local mode
        # is single-process, and an extra connection would fight the reindex for the lock).
        self._stale_detector.qdrant = self._qdrant
        return self._stale_detector

    @property
    def embedder(self) -> Embedder:
        if self._embedder is None:
            self._embedder = Embedder(self.settings.embeddings.model, self.settings.embeddings.batch_size)
        return self._embedder

    def run(
        self,
        source: str,
        start_date: date | None = None,
        end_date: date | None = None,
        max_documents: int | None = None,
        index: bool = True,
    ) -> IngestionStats:
        if source not in SOURCE_REGISTRY:
            raise ValueError(f"Unknown source: {source}. Available: {list(SOURCE_REGISTRY)}")

        config = load_source_config(source)
        if not config.get("enabled", True):
            raise ValueError(f"Source {source} is disabled")

        fetcher = SOURCE_REGISTRY[source](config)
        stats = IngestionStats(source=source)
        batch_chunks, batch_embeddings = [], []

        if index:
            _ = self.qdrant  # open the index once so staleness propagates from the first doc

        logger.info("Ingestion started: source=%s start=%s end=%s", source, start_date, end_date)

        for doc_create in fetcher.fetch(start_date, end_date, max_documents):
            stats.fetched += 1
            natural_key = doc_create.compute_natural_key()
            self._log(source, "fetched", natural_key=natural_key)

            try:
                action = self._process_document(doc_create)
                setattr(stats, action, getattr(stats, action) + 1)
                doc = self.sqlite.find_by_natural_key(natural_key) or (
                    self.dedup.check(doc_create).existing if action == "skipped" else None
                )
                if doc:
                    self._log(source, action, document_id=doc.id, natural_key=natural_key)

                if index and action in ("new", "updated"):
                    saved = self.sqlite.find_by_natural_key(doc_create.compute_natural_key())
                    if saved:
                        self.qdrant.delete_by_document_id(saved.id)
                        chunks = document_to_chunks(saved)
                        if chunks:
                            embeddings = self.embedder.embed([c.text for c in chunks])
                            batch_chunks.extend(chunks)
                            batch_embeddings.extend(embeddings)
                            if len(batch_chunks) >= self.settings.ingestion.batch_commit_size:
                                self.qdrant.upsert_chunks(batch_chunks, batch_embeddings)
                                batch_chunks, batch_embeddings = [], []

            except Exception as e:
                stats.failed += 1
                self._log(source, "failed", natural_key=natural_key, message=str(e))
                logger.error("Ingestion failed for %s: %s", natural_key, e)

        if batch_chunks:
            self.qdrant.upsert_chunks(batch_chunks, batch_embeddings)

        stats.complete()
        self.sqlite.save_ingestion_stats(stats)
        logger.info(
            "Ingestion complete: fetched=%d new=%d updated=%d skipped=%d failed=%d",
            stats.fetched, stats.new, stats.updated, stats.skipped, stats.failed,
        )
        return stats

    def run_all_sources(
        self,
        start_date: date | None = None,
        end_date: date | None = None,
        max_per_source: int | None = None,
        index: bool = True,
    ) -> dict[str, IngestionStats]:
        results = {}
        for source in SOURCE_REGISTRY:
            results[source] = self.run(source, start_date, end_date, max_per_source, index)
        return results

    def _process_document(self, doc_create: DocumentCreate) -> str:
        result = self.dedup.check(doc_create)

        if result.action == "skipped":
            assert result.existing
            result.existing.last_checked_date = now_utc()
            self.sqlite.update_document(result.existing)
            return "skipped"

        if result.action == "updated" and result.existing:
            doc = Document(
                **doc_create.model_dump(),
                id=result.existing.id,
                fetch_date=result.existing.fetch_date,
                last_checked_date=now_utc(),
            )
            self.sqlite.update_document(doc)
            self.stale_detector.detect_superseded(doc, [result.existing])
            return "updated"

        self.sqlite.insert_document(Document(**doc_create.model_dump()))
        return "new"

    def _log(self, source: str, action: str, document_id: str | None = None,
             natural_key: str | None = None, message: str | None = None) -> None:
        self.sqlite.log_ingestion(IngestionLogEntry(
            source=source, action=action, document_id=document_id,
            natural_key=natural_key, message=message,
        ))

    def run_stale_detection(self, check_urls: bool = True) -> StaleReport:
        self.stale_detector.run_full_check(check_urls=check_urls)
        report = self.sqlite.generate_stale_report()
        report_path = resolve_path("data/stale_report.json")
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(json.dumps(report.model_dump(mode="json"), indent=2, default=str))
        return report

    def reindex_all(self, limit: int | None = None) -> int:
        docs = self.sqlite.get_documents_for_indexing(limit=limit)
        total_chunks = 0
        batch_chunks, batch_embeddings = [], []

        for doc in docs:
            chunks = document_to_chunks(doc)
            if not chunks:
                continue
            embeddings = self.embedder.embed([c.text for c in chunks])
            batch_chunks.extend(chunks)
            batch_embeddings.extend(embeddings)
            if len(batch_chunks) >= self.settings.ingestion.batch_commit_size:
                self.qdrant.upsert_chunks(batch_chunks, batch_embeddings)
                total_chunks += len(batch_chunks)
                batch_chunks, batch_embeddings = [], []

        if batch_chunks:
            self.qdrant.upsert_chunks(batch_chunks, batch_embeddings)
            total_chunks += len(batch_chunks)

        stats = IngestionStats(source="reindex", new=total_chunks)
        stats.complete()
        self.sqlite.save_ingestion_stats(stats)
        return total_chunks
