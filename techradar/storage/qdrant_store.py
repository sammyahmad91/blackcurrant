"""Qdrant vector store."""

from __future__ import annotations

from hashlib import md5
from pathlib import Path
from typing import Any
from uuid import UUID

from qdrant_client import QdrantClient
from qdrant_client.models import (
    Distance,
    FieldCondition,
    Filter,
    MatchAny,
    MatchValue,
    PointStruct,
    VectorParams,
)

from techradar.models.document import Chunk
from techradar.utils.logging import get_logger

logger = get_logger(__name__)


def _str_to_uuid(s: str) -> str:
    """Deterministic UUID from string for Qdrant point IDs."""
    return str(UUID(md5(s.encode()).hexdigest()))


class QdrantStore:
    def __init__(self, path: Path, collection_name: str, dimension: int = 384):
        self.path = path
        self.collection_name = collection_name
        self.dimension = dimension
        self.path.mkdir(parents=True, exist_ok=True)
        self.client = QdrantClient(path=str(self.path))
        self._ensure_collection()

    def _ensure_collection(self) -> None:
        collections = [c.name for c in self.client.get_collections().collections]
        if self.collection_name not in collections:
            self.client.create_collection(
                collection_name=self.collection_name,
                vectors_config=VectorParams(size=self.dimension, distance=Distance.COSINE),
            )
            logger.info("Created Qdrant collection: %s", self.collection_name)

    def upsert_chunks(self, chunks: list[Chunk], embeddings: list[list[float]]) -> None:
        if not chunks:
            return
        points = []
        for chunk, vector in zip(chunks, embeddings):
            payload = {
                "chunk_id": chunk.id,
                "document_id": chunk.document_id,
                "chunk_index": chunk.chunk_index,
                "text": chunk.text,
                "token_count": chunk.token_count,
                "kb_bucket": chunk.kb_bucket,
                "source": chunk.source,
                "document_type": chunk.document_type,
                "publication_date": chunk.publication_date.isoformat() if chunk.publication_date else None,
                "is_stale": chunk.is_stale,
                "title": chunk.title,
                "canonical_url": chunk.canonical_url,
                "arxiv_id": chunk.arxiv_id,
                "doi": chunk.doi,
            }
            points.append(
                PointStruct(id=_str_to_uuid(chunk.id), vector=vector, payload=payload)
            )
        self.client.upsert(collection_name=self.collection_name, points=points)

    def delete_by_document_id(self, document_id: str) -> None:
        self.client.delete(
            collection_name=self.collection_name,
            points_selector=Filter(
                must=[FieldCondition(key="document_id", match=MatchValue(value=document_id))]
            ),
        )

    def set_stale_by_document_id(self, document_id: str) -> None:
        """Mark every chunk of a document stale so retrieval filters can exclude it."""
        self.client.set_payload(
            collection_name=self.collection_name,
            payload={"is_stale": True},
            points=Filter(
                must=[FieldCondition(key="document_id", match=MatchValue(value=document_id))]
            ),
        )

    def search(
        self,
        query_vector: list[float],
        document_ids: list[str] | None = None,
        buckets: list[str] | None = None,
        source: str | None = None,
        exclude_stale: bool = True,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        """Search with metadata filtering applied at the index level, before the ANN scan."""
        must_conditions = []
        if buckets:
            must_conditions.append(
                FieldCondition(key="kb_bucket", match=MatchAny(any=buckets))
            )
        if source:
            must_conditions.append(
                FieldCondition(key="source", match=MatchValue(value=source))
            )
        if exclude_stale:
            must_conditions.append(
                FieldCondition(key="is_stale", match=MatchValue(value=False))
            )
        if document_ids is not None:
            if not document_ids:
                return []
            must_conditions.append(
                FieldCondition(key="document_id", match=MatchAny(any=document_ids))
            )

        query_filter = Filter(must=must_conditions) if must_conditions else None

        response = self.client.query_points(
            collection_name=self.collection_name,
            query=query_vector,
            query_filter=query_filter,
            limit=limit,
            with_payload=True,
        )

        return [
            {
                "chunk_id": (hit.payload or {}).get("chunk_id", ""),
                "document_id": (hit.payload or {}).get("document_id", ""),
                "score": hit.score,
                "text": (hit.payload or {}).get("text", ""),
                "title": (hit.payload or {}).get("title", ""),
                "canonical_url": (hit.payload or {}).get("canonical_url", ""),
                "kb_bucket": (hit.payload or {}).get("kb_bucket", ""),
                "source": (hit.payload or {}).get("source", ""),
                "publication_date": (hit.payload or {}).get("publication_date"),
                "is_stale": (hit.payload or {}).get("is_stale", False),
                "arxiv_id": (hit.payload or {}).get("arxiv_id"),
                "doi": (hit.payload or {}).get("doi"),
            }
            for hit in response.points
        ]

    def count_points(self) -> int:
        info = self.client.get_collection(self.collection_name)
        return info.points_count or 0

    def close(self) -> None:
        self.client.close()
