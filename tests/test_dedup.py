"""Tests for deduplication."""

import tempfile
from pathlib import Path

from techradar.ingestion.dedup import Deduplicator
from techradar.models.document import Document, DocumentCreate, StorageMode
from techradar.storage.sqlite_store import SQLiteStore


def _store():
    return SQLiteStore(Path(tempfile.mkdtemp()) / "test.db")


def _doc(**kwargs):
    defaults = dict(
        canonical_url="https://arxiv.org/abs/2401.00001",
        source="arxiv",
        document_type="research_paper",
        kb_bucket="research",
        title="Grid Forecasting",
        abstract="ML for power systems.",
        arxiv_id="2401.00001v1",
        doi="10.48550/arXiv.2401.00001",
        version="v1",
        storage_mode=StorageMode.ABSTRACT_ONLY,
    )
    defaults.update(kwargs)
    return DocumentCreate(**defaults)


def test_idempotent_natural_key_skip():
    store = _store()
    dedup = Deduplicator(store)
    dc = _doc()
    dc.natural_key = dc.compute_natural_key()
    dc.content_hash = dc.compute_content_hash(dc.content_for_hash())
    store.insert_document(Document(**dc.model_dump()))
    assert dedup.check(_doc()).action == "skipped"


def test_doi_match_skip():
    store = _store()
    dedup = Deduplicator(store)
    dc = _doc()
    dc.natural_key = dc.compute_natural_key()
    dc.content_hash = dc.compute_content_hash(dc.content_for_hash())
    store.insert_document(Document(**dc.model_dump()))
    other = _doc(canonical_url="https://other.example/1", arxiv_id="9999.00001", version="v1")
    assert dedup.check(other).action == "skipped"


def test_new_document():
    store = _store()
    dedup = Deduplicator(store)
    dc = _doc(arxiv_id="8888.00001v1", doi=None, canonical_url="https://arxiv.org/abs/8888.00001")
    assert dedup.check(dc).action == "new"
