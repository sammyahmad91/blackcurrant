"""SQLite metadata store."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, datetime
from pathlib import Path
from typing import Any

from techradar.models.document import (
    Document,
    IngestionLogEntry,
    IngestionStats,
    KBStatus,
    StaleDocument,
    StaleReport,
    StorageMode,
)
from techradar.utils.logging import get_logger
from techradar.utils.time import now_utc

logger = get_logger(__name__)

SCHEMA = """
CREATE TABLE IF NOT EXISTS documents (
    id TEXT PRIMARY KEY,
    canonical_url TEXT NOT NULL,
    source TEXT NOT NULL,
    document_type TEXT NOT NULL,
    kb_bucket TEXT NOT NULL,
    publication_date TEXT,
    effective_until TEXT,
    fetch_date TEXT NOT NULL,
    last_checked_date TEXT NOT NULL,
    title TEXT NOT NULL,
    abstract TEXT,
    full_text TEXT,
    domain_tags TEXT NOT NULL DEFAULT '[]',
    arxiv_id TEXT,
    doi TEXT,
    osti_id TEXT,
    docket_number TEXT,
    version TEXT,
    superseded_by TEXT,
    storage_mode TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    natural_key TEXT NOT NULL UNIQUE,
    is_stale INTEGER NOT NULL DEFAULT 0,
    stale_reason TEXT
);

CREATE INDEX IF NOT EXISTS idx_documents_doi ON documents(doi);
CREATE INDEX IF NOT EXISTS idx_documents_arxiv_id ON documents(arxiv_id);
CREATE INDEX IF NOT EXISTS idx_documents_source ON documents(source);
CREATE INDEX IF NOT EXISTS idx_documents_bucket ON documents(kb_bucket);
CREATE INDEX IF NOT EXISTS idx_documents_natural_key ON documents(natural_key);
CREATE INDEX IF NOT EXISTS idx_documents_stale ON documents(is_stale);
CREATE INDEX IF NOT EXISTS idx_documents_pub_date ON documents(publication_date);

CREATE TABLE IF NOT EXISTS ingestion_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp TEXT NOT NULL,
    source TEXT NOT NULL,
    action TEXT NOT NULL,
    document_id TEXT,
    natural_key TEXT,
    message TEXT
);

CREATE TABLE IF NOT EXISTS ingestion_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source TEXT NOT NULL,
    fetched INTEGER DEFAULT 0,
    new INTEGER DEFAULT 0,
    updated INTEGER DEFAULT 0,
    skipped INTEGER DEFAULT 0,
    failed INTEGER DEFAULT 0,
    started_at TEXT NOT NULL,
    completed_at TEXT
);
"""


class SQLiteStore:
    def __init__(self, db_path: Path):
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(SCHEMA)
            # Lightweight migration for databases created before effective_until existed.
            cols = {r["name"] for r in conn.execute("PRAGMA table_info(documents)")}
            if "effective_until" not in cols:
                conn.execute("ALTER TABLE documents ADD COLUMN effective_until TEXT")

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _row_to_document(self, row: sqlite3.Row) -> Document:
        return Document(
            id=row["id"],
            canonical_url=row["canonical_url"],
            source=row["source"],
            document_type=row["document_type"],
            kb_bucket=row["kb_bucket"],
            publication_date=date.fromisoformat(row["publication_date"]) if row["publication_date"] else None,
            effective_until=date.fromisoformat(row["effective_until"]) if row["effective_until"] else None,
            fetch_date=datetime.fromisoformat(row["fetch_date"]),
            last_checked_date=datetime.fromisoformat(row["last_checked_date"]),
            title=row["title"],
            abstract=row["abstract"],
            full_text=row["full_text"],
            domain_tags=json.loads(row["domain_tags"]),
            arxiv_id=row["arxiv_id"],
            doi=row["doi"],
            osti_id=row["osti_id"],
            docket_number=row["docket_number"],
            version=row["version"],
            superseded_by=row["superseded_by"],
            storage_mode=StorageMode(row["storage_mode"]),
            content_hash=row["content_hash"],
            natural_key=row["natural_key"],
            is_stale=bool(row["is_stale"]),
            stale_reason=row["stale_reason"],
        )

    def find_by_doi(self, doi: str) -> Document | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM documents WHERE doi = ?", (doi,)).fetchone()
            return self._row_to_document(row) if row else None

    def find_by_arxiv_id(self, arxiv_id: str) -> Document | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM documents WHERE arxiv_id = ?", (arxiv_id,)).fetchone()
            return self._row_to_document(row) if row else None

    def find_by_natural_key(self, natural_key: str) -> Document | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM documents WHERE natural_key = ?", (natural_key,)).fetchone()
            return self._row_to_document(row) if row else None

    def find_similar_by_title_abstract(self, title: str, abstract: str) -> list[Document]:
        from techradar.utils.text import title_abstract_similarity

        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM documents").fetchall()

        results = []
        for row in rows:
            doc = self._row_to_document(row)
            sim = title_abstract_similarity(title, abstract or "", doc.title, doc.abstract or "")
            if sim >= 0.85:
                results.append(doc)
        return results

    def insert_document(self, doc: Document) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO documents (
                    id, canonical_url, source, document_type, kb_bucket,
                    publication_date, effective_until, fetch_date, last_checked_date, title, abstract,
                    full_text, domain_tags, arxiv_id, doi, osti_id, docket_number,
                    version, superseded_by, storage_mode, content_hash, natural_key,
                    is_stale, stale_reason
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    doc.id, doc.canonical_url, doc.source, doc.document_type, doc.kb_bucket,
                    doc.publication_date.isoformat() if doc.publication_date else None,
                    doc.effective_until.isoformat() if doc.effective_until else None,
                    doc.fetch_date.isoformat(), doc.last_checked_date.isoformat(),
                    doc.title, doc.abstract, doc.full_text, json.dumps(doc.domain_tags),
                    doc.arxiv_id, doc.doi, doc.osti_id, doc.docket_number, doc.version,
                    doc.superseded_by, doc.storage_mode.value, doc.content_hash, doc.natural_key,
                    int(doc.is_stale), doc.stale_reason,
                ),
            )

    def update_document(self, doc: Document) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE documents SET
                    canonical_url=?, source=?, document_type=?, kb_bucket=?,
                    publication_date=?, effective_until=?, fetch_date=?, last_checked_date=?, title=?,
                    abstract=?, full_text=?, domain_tags=?, arxiv_id=?, doi=?,
                    osti_id=?, docket_number=?, version=?, superseded_by=?,
                    storage_mode=?, content_hash=?, natural_key=?, is_stale=?, stale_reason=?
                WHERE id=?
                """,
                (
                    doc.canonical_url, doc.source, doc.document_type, doc.kb_bucket,
                    doc.publication_date.isoformat() if doc.publication_date else None,
                    doc.effective_until.isoformat() if doc.effective_until else None,
                    doc.fetch_date.isoformat(), doc.last_checked_date.isoformat(),
                    doc.title, doc.abstract, doc.full_text, json.dumps(doc.domain_tags),
                    doc.arxiv_id, doc.doi, doc.osti_id, doc.docket_number, doc.version,
                    doc.superseded_by, doc.storage_mode.value, doc.content_hash, doc.natural_key,
                    int(doc.is_stale), doc.stale_reason, doc.id,
                ),
            )

    def get_document(self, doc_id: str) -> Document | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM documents WHERE id = ?", (doc_id,)).fetchone()
            return self._row_to_document(row) if row else None

    def get_documents_for_indexing(
        self,
        bucket: str | None = None,
        exclude_stale: bool = False,
        limit: int | None = None,
    ) -> list[Document]:
        query = "SELECT * FROM documents WHERE 1=1"
        params: list[Any] = []
        if bucket:
            query += " AND kb_bucket = ?"
            params.append(bucket)
        if exclude_stale:
            query += " AND is_stale = 0"
        if limit:
            query += f" LIMIT {int(limit)}"
        with self._connect() as conn:
            rows = conn.execute(query, params).fetchall()
            return [self._row_to_document(r) for r in rows]

    def filter_document_ids(
        self,
        buckets: list[str] | None = None,
        date_from: date | None = None,
        date_to: date | None = None,
        exclude_stale: bool = True,
        source: str | None = None,
    ) -> list[str]:
        """Pre-filter document IDs before vector search."""
        query = "SELECT id FROM documents WHERE 1=1"
        params: list[Any] = []
        if buckets:
            placeholders = ",".join("?" * len(buckets))
            query += f" AND kb_bucket IN ({placeholders})"
            params.extend(buckets)
        if date_from:
            query += " AND publication_date >= ?"
            params.append(date_from.isoformat())
        if date_to:
            query += " AND publication_date <= ?"
            params.append(date_to.isoformat())
        if exclude_stale:
            query += " AND is_stale = 0"
        if source:
            query += " AND source = ?"
            params.append(source)
        with self._connect() as conn:
            rows = conn.execute(query, params).fetchall()
            return [r["id"] for r in rows]

    def find_expired(self, today: date) -> list[Document]:
        """Live documents whose effective period has ended."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM documents "
                "WHERE effective_until IS NOT NULL AND effective_until < ? AND is_stale = 0",
                (today.isoformat(),),
            ).fetchall()
        return [self._row_to_document(r) for r in rows]

    def mark_stale(self, doc_id: str, reason: str, superseded_by: str | None = None) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE documents SET is_stale=1, stale_reason=?, superseded_by=?, last_checked_date=? WHERE id=?",
                (reason, superseded_by, now_utc().isoformat(), doc_id),
            )

    def get_stale_documents(self) -> list[StaleDocument]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM documents WHERE is_stale = 1").fetchall()
        results = []
        for row in rows:
            reason = row["stale_reason"] or "unknown"
            results.append(
                StaleDocument(
                    document_id=row["id"],
                    title=row["title"],
                    canonical_url=row["canonical_url"],
                    source=row["source"],
                    reason=reason,
                    superseded_by=row["superseded_by"],
                )
            )
        return results

    def generate_stale_report(self) -> StaleReport:
        stale_docs = self.get_stale_documents()
        expired = sum(1 for d in stale_docs if d.reason == "expired")
        superseded = sum(1 for d in stale_docs if d.reason == "superseded")
        deprecated = sum(1 for d in stale_docs if d.reason == "deprecated")
        return StaleReport(
            total_stale=len(stale_docs),
            expired=expired,
            superseded=superseded,
            deprecated=deprecated,
            documents=stale_docs,
        )

    def log_ingestion(self, entry: IngestionLogEntry) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO ingestion_logs (timestamp, source, action, document_id, natural_key, message) VALUES (?,?,?,?,?,?)",
                (
                    entry.timestamp.isoformat(), entry.source, entry.action,
                    entry.document_id, entry.natural_key, entry.message,
                ),
            )

    def save_ingestion_stats(self, stats: IngestionStats) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO ingestion_runs (source, fetched, new, updated, skipped, failed, started_at, completed_at)
                VALUES (?,?,?,?,?,?,?,?)
                """,
                (
                    stats.source, stats.fetched, stats.new, stats.updated,
                    stats.skipped, stats.failed,
                    stats.started_at.isoformat(),
                    stats.completed_at.isoformat() if stats.completed_at else None,
                ),
            )

    def get_kb_status(self, chunk_count: int = 0) -> KBStatus:
        with self._connect() as conn:
            total = conn.execute("SELECT COUNT(*) as c FROM documents").fetchone()["c"]
            stale = conn.execute("SELECT COUNT(*) as c FROM documents WHERE is_stale=1").fetchone()["c"]
            bucket_rows = conn.execute(
                "SELECT kb_bucket, COUNT(*) as c FROM documents GROUP BY kb_bucket"
            ).fetchall()
            source_rows = conn.execute(
                "SELECT source, COUNT(*) as c FROM documents GROUP BY source"
            ).fetchall()
            fetch_rows = conn.execute(
                """
                SELECT source, MAX(completed_at) as last_fetch
                FROM ingestion_runs
                WHERE completed_at IS NOT NULL AND source != 'reindex'
                GROUP BY source
                """
            ).fetchall()
            index_row = conn.execute(
                "SELECT MAX(completed_at) as ts FROM ingestion_runs WHERE source = 'reindex'"
            ).fetchone()

        last_fetch = {
            r["source"]: datetime.fromisoformat(r["last_fetch"]) if r["last_fetch"] else None
            for r in fetch_rows
        }

        return KBStatus(
            total_documents=total,
            total_chunks=chunk_count,
            buckets={r["kb_bucket"]: r["c"] for r in bucket_rows},
            sources={r["source"]: r["c"] for r in source_rows},
            stale_count=stale,
            last_fetch_by_source=last_fetch,
            index_freshness=datetime.fromisoformat(index_row["ts"]) if index_row and index_row["ts"] else None,
        )

    def count_documents(self) -> int:
        with self._connect() as conn:
            return conn.execute("SELECT COUNT(*) as c FROM documents").fetchone()["c"]
