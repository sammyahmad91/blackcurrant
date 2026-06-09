"""Text processing utilities."""

from __future__ import annotations

import re

import tiktoken


def get_encoder(encoding_name: str = "cl100k_base") -> tiktoken.Encoding:
    return tiktoken.get_encoding(encoding_name)


def count_tokens(text: str, encoding_name: str = "cl100k_base") -> int:
    return len(get_encoder(encoding_name).encode(text))


def chunk_text(
    text: str,
    max_tokens: int = 512,
    overlap_tokens: int = 100,
    encoding_name: str = "cl100k_base",
) -> list[str]:
    if not text or not text.strip():
        return []

    enc = get_encoder(encoding_name)
    tokens = enc.encode(text)
    if len(tokens) <= max_tokens:
        return [text]

    chunks: list[str] = []
    start = 0
    while start < len(tokens):
        end = min(start + max_tokens, len(tokens))
        chunks.append(enc.decode(tokens[start:end]))
        if end >= len(tokens):
            break
        start = end - overlap_tokens
    return chunks


def normalize_text(text: str) -> str:
    return re.sub(r"\s+", " ", text.lower().strip())


def title_abstract_similarity(title_a: str, abstract_a: str, title_b: str, abstract_b: str) -> float:
    def tokens(t: str, a: str) -> set[str]:
        return set(normalize_text(f"{t} {a}").split())

    a, b = tokens(title_a, abstract_a), tokens(title_b, abstract_b)
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)
