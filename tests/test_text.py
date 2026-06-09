"""Tests for text utilities."""

from techradar.utils.text import chunk_text, count_tokens, title_abstract_similarity


def test_count_tokens():
    assert count_tokens("hello world") > 0


def test_chunk_text_overlap():
    text = "word " * 600
    chunks = chunk_text(text, max_tokens=100, overlap_tokens=20)
    assert len(chunks) > 1


def test_similarity_identical():
    sim = title_abstract_similarity("Grid ML", "Abstract about grid", "Grid ML", "Abstract about grid")
    assert sim == 1.0


def test_similarity_different():
    sim = title_abstract_similarity("Grid ML", "power systems", "GPU inference", "neural networks")
    assert sim < 0.5
