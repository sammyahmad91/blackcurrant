"""Tests for document models."""

from techradar.models.document import DocumentCreate, StorageMode


def test_natural_key():
    doc = DocumentCreate(
        canonical_url="https://arxiv.org/abs/2401.00001",
        source="arxiv",
        document_type="research_paper",
        kb_bucket="energy_systems",
        title="Test Paper",
        version="v2",
    )
    assert doc.compute_natural_key() == "https://arxiv.org/abs/2401.00001#v2"


def test_content_hash_deterministic():
    doc = DocumentCreate(
        canonical_url="https://example.com",
        source="test",
        document_type="test",
        kb_bucket="energy_systems",
        title="Hello",
        abstract="World",
    )
    h1 = doc.compute_content_hash(doc.content_for_hash())
    h2 = doc.compute_content_hash(doc.content_for_hash())
    assert h1 == h2
    assert len(h1) == 64


def test_storage_modes():
    assert StorageMode.FULL_TEXT.value == "FULL_TEXT"
    assert StorageMode.ABSTRACT_ONLY.value == "ABSTRACT_ONLY"
    assert StorageMode.LINK_ONLY.value == "LINK_ONLY"
