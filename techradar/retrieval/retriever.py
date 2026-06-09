"""RAG retriever: metadata pre-filter → dense search → cross-encoder rerank."""

from __future__ import annotations

import math
from datetime import date

from techradar.config import load_settings
from techradar.models.document import RetrievalResult, SearchFilters
from techradar.retrieval.embedder import Embedder
from techradar.retrieval.reranker import Reranker
from techradar.storage.qdrant_store import QdrantStore
from techradar.storage.sqlite_store import SQLiteStore
from techradar.utils.time import now_utc


class Retriever:
    def __init__(
        self,
        sqlite_store: SQLiteStore,
        qdrant_store: QdrantStore,
        embedder: Embedder | None = None,
        reranker: Reranker | None = None,
    ):
        self.settings = load_settings()
        self.sqlite = sqlite_store
        self.qdrant = qdrant_store
        self.embedder = embedder or Embedder(
            self.settings.embeddings.model, self.settings.embeddings.batch_size
        )
        self.reranker = reranker or Reranker(self.settings.reranker.model)

    def search(
        self,
        query: str,
        filters: SearchFilters | None = None,
        top_k: int | None = None,
    ) -> list[RetrievalResult]:
        filters = filters or SearchFilters()
        top_k = top_k or self.settings.retrieval.default_top_k
        candidate_limit = top_k * self.settings.retrieval.candidate_multiplier

        # Bucket, source and staleness are indexed payload fields, so Qdrant filters
        # them before the vector scan. Publication date is only stored in SQLite, so we
        # fall back to a metadata pre-filter when (and only when) a date bound is set.
        allowed_doc_ids = None
        if filters.date_from or filters.date_to:
            allowed_doc_ids = self.sqlite.filter_document_ids(
                buckets=filters.buckets,
                date_from=filters.date_from,
                date_to=filters.date_to,
                exclude_stale=filters.exclude_stale,
                source=filters.source,
            )
            if not allowed_doc_ids:
                return []

        hits = self.qdrant.search(
            query_vector=self.embedder.embed_query(query),
            document_ids=allowed_doc_ids,
            buckets=filters.buckets,
            source=filters.source,
            exclude_stale=filters.exclude_stale,
            limit=candidate_limit,
        )
        if not hits:
            return []

        reranked = self.reranker.rerank(
            query, [h["text"] for h in hits], top_k=self.settings.reranker.top_k
        )

        results: list[RetrievalResult] = []
        for orig_idx, rerank_score in reranked[:top_k]:
            hit = hits[orig_idx]
            doc = self.sqlite.get_document(hit["document_id"])
            pub_date = None
            if hit.get("publication_date"):
                try:
                    pub_date = date.fromisoformat(hit["publication_date"])
                except ValueError:
                    pass
            results.append(RetrievalResult(
                chunk_id=hit["chunk_id"],
                document_id=hit["document_id"],
                score=hit["score"],
                rerank_score=rerank_score,
                text=hit["text"],
                title=hit["title"],
                canonical_url=hit["canonical_url"],
                kb_bucket=hit["kb_bucket"],
                source=hit["source"],
                publication_date=pub_date,
                is_stale=hit.get("is_stale", False),
                stale_reason=doc.stale_reason if doc else None,
                freshness_timestamp=doc.last_checked_date if doc else now_utc(),
            ))
        return results

    def avg_confidence(self, results: list[RetrievalResult]) -> float:
        """Mean retrieval confidence, normalizing cross-encoder logits to 0-1 via sigmoid."""
        if not results:
            return 0.0

        def norm(score: float) -> float:
            return 1.0 / (1.0 + math.exp(-score))

        scores = [norm(r.rerank_score) if r.rerank_score is not None else r.score for r in results]
        return sum(scores) / len(scores)
