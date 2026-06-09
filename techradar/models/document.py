"""Document schema and related models."""

from __future__ import annotations

from datetime import date, datetime
from enum import Enum
from hashlib import sha256
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field, computed_field

from techradar.utils.time import now_utc


class StorageMode(str, Enum):
    FULL_TEXT = "FULL_TEXT"
    ABSTRACT_ONLY = "ABSTRACT_ONLY"
    LINK_ONLY = "LINK_ONLY"


class DocumentCreate(BaseModel):
    """Input model for ingestion before persistence."""

    canonical_url: str
    source: str
    document_type: str
    kb_bucket: str
    title: str
    abstract: str | None = None
    full_text: str | None = None
    domain_tags: list[str] = Field(default_factory=list)
    publication_date: date | None = None
    effective_until: date | None = None
    arxiv_id: str | None = None
    doi: str | None = None
    osti_id: str | None = None
    docket_number: str | None = None
    version: str | None = None
    storage_mode: StorageMode = StorageMode.ABSTRACT_ONLY
    content_hash: str | None = None
    natural_key: str | None = None

    def compute_natural_key(self) -> str:
        version = self.version or "v1"
        return f"{self.canonical_url}#{version}"

    def compute_content_hash(self, content: str) -> str:
        return sha256(content.encode("utf-8")).hexdigest()

    def content_for_hash(self) -> str:
        parts = [self.title, self.abstract or "", self.full_text or ""]
        return "\n".join(parts)


class Document(DocumentCreate):
    """Persisted document with system fields."""

    id: str = Field(default_factory=lambda: str(uuid4()))
    fetch_date: datetime = Field(default_factory=now_utc)
    last_checked_date: datetime = Field(default_factory=now_utc)
    superseded_by: str | None = None
    is_stale: bool = False
    stale_reason: str | None = None

    @computed_field  # type: ignore[prop-decorator]
    @property
    def freshness_timestamp(self) -> datetime:
        return self.last_checked_date


class Chunk(BaseModel):
    """Vector-indexed text chunk inheriting bucket metadata."""

    id: str = Field(default_factory=lambda: str(uuid4()))
    document_id: str
    chunk_index: int
    text: str
    token_count: int
    kb_bucket: str
    source: str
    document_type: str
    publication_date: date | None = None
    is_stale: bool = False
    title: str
    canonical_url: str
    arxiv_id: str | None = None
    doi: str | None = None


class SearchFilters(BaseModel):
    buckets: list[str] | None = None
    date_from: date | None = None
    date_to: date | None = None
    exclude_stale: bool = True
    source: str | None = None


class RetrievalResult(BaseModel):
    chunk_id: str
    document_id: str
    score: float
    rerank_score: float | None = None
    text: str
    title: str
    canonical_url: str
    kb_bucket: str
    source: str
    publication_date: date | None = None
    is_stale: bool = False
    stale_reason: str | None = None
    freshness_timestamp: datetime | None = None


class IngestionStats(BaseModel):
    source: str
    fetched: int = 0
    new: int = 0
    updated: int = 0
    skipped: int = 0
    failed: int = 0
    started_at: datetime = Field(default_factory=now_utc)
    completed_at: datetime | None = None

    def complete(self) -> IngestionStats:
        self.completed_at = now_utc()
        return self


class IngestionLogEntry(BaseModel):
    timestamp: datetime = Field(default_factory=now_utc)
    source: str
    action: str  # fetched, new, updated, skipped, failed
    document_id: str | None = None
    natural_key: str | None = None
    message: str | None = None


class StaleDocument(BaseModel):
    document_id: str
    title: str
    canonical_url: str
    source: str
    reason: str  # expired, superseded, deprecated
    detected_at: datetime = Field(default_factory=now_utc)
    superseded_by: str | None = None


class StaleReport(BaseModel):
    generated_at: datetime = Field(default_factory=now_utc)
    total_stale: int = 0
    expired: int = 0
    superseded: int = 0
    deprecated: int = 0
    documents: list[StaleDocument] = Field(default_factory=list)


class KBStatus(BaseModel):
    total_documents: int
    total_chunks: int
    buckets: dict[str, int]
    sources: dict[str, int]
    stale_count: int
    last_fetch_by_source: dict[str, datetime | None]
    index_freshness: datetime | None
    freshness_timestamp: datetime = Field(default_factory=now_utc)


class ResearchBrief(BaseModel):
    query: str
    key_findings: list[str]
    evidence: list[dict[str, Any]]
    citations: list[dict[str, Any]]
    confidence: float
    regulatory_conflicts: list[str]
    knowledge_gaps: list[str]
    follow_up_questions: list[str]
    stale_citations: list[str] = Field(default_factory=list)
    resolution_path: str = "kb_only"
    generated_at: datetime = Field(default_factory=now_utc)
