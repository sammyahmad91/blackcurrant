"""Shared service factory."""

from __future__ import annotations

from functools import lru_cache

from techradar.config import load_settings, resolve_path
from techradar.ingestion.pipeline import IngestionPipeline
from techradar.retrieval.retriever import Retriever
from techradar.storage.qdrant_store import QdrantStore
from techradar.storage.sqlite_store import SQLiteStore


@lru_cache
def get_sqlite_store() -> SQLiteStore:
    return SQLiteStore(resolve_path(load_settings().storage.sqlite_path))


_qdrant: QdrantStore | None = None


def get_qdrant_store() -> QdrantStore:
    global _qdrant
    if _qdrant is None:
        s = load_settings()
        _qdrant = QdrantStore(resolve_path(s.storage.qdrant_path), s.storage.collection_name, s.embeddings.dimension)
    return _qdrant


def get_retriever() -> Retriever:
    return Retriever(get_sqlite_store(), get_qdrant_store())


def get_pipeline() -> IngestionPipeline:
    return IngestionPipeline(sqlite_store=get_sqlite_store())


def close_stores() -> None:
    global _qdrant
    if _qdrant is not None:
        _qdrant.close()
        _qdrant = None
