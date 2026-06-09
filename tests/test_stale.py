"""Tests for staleness detection."""

import tempfile
from datetime import date
from pathlib import Path

from techradar.ingestion.stale import StaleDetector
from techradar.models.document import Document, DocumentCreate, StorageMode
from techradar.storage.sqlite_store import SQLiteStore


def _store():
    return SQLiteStore(Path(tempfile.mkdtemp()) / "test.db")


def _doc(url: str, **kwargs) -> Document:
    dc = DocumentCreate(
        canonical_url=url,
        source="ferc",
        document_type="regulatory_filing",
        kb_bucket="regulatory",
        title="Order",
        version="v1",
        storage_mode=StorageMode.ABSTRACT_ONLY,
        **kwargs,
    )
    dc.natural_key = dc.compute_natural_key()
    dc.content_hash = dc.compute_content_hash(dc.content_for_hash())
    return Document(**dc.model_dump())


def test_expired_effective_period_is_flagged():
    store = _store()
    store.insert_document(_doc("https://ferc.gov/1", effective_until=date(2020, 1, 1)))
    detector = StaleDetector(store)

    assert detector.detect_expired(today=date(2026, 6, 8)) == 1
    flagged = store.get_stale_documents()
    assert len(flagged) == 1
    assert flagged[0].reason == "expired"


def test_future_effective_period_is_not_flagged():
    store = _store()
    store.insert_document(_doc("https://ferc.gov/2", effective_until=date(2030, 1, 1)))
    store.insert_document(_doc("https://ferc.gov/3"))  # no effective_until

    assert StaleDetector(store).detect_expired(today=date(2026, 6, 8)) == 0
    assert store.get_stale_documents() == []
