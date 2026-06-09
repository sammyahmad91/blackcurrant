"""Cross-encoder reranker."""

from __future__ import annotations

from sentence_transformers import CrossEncoder

from techradar.utils.logging import get_logger

logger = get_logger(__name__)


class Reranker:
    def __init__(self, model_name: str = "cross-encoder/ms-marco-MiniLM-L-6-v2"):
        self.model_name = model_name
        logger.info("Loading reranker model: %s", model_name)
        self._model = CrossEncoder(model_name)

    def rerank(self, query: str, passages: list[str], top_k: int = 10) -> list[tuple[int, float]]:
        if not passages:
            return []
        scores = self._model.predict([[query, p] for p in passages])
        ranked = sorted(enumerate(scores), key=lambda x: x[1], reverse=True)
        return [(idx, float(score)) for idx, score in ranked[:top_k]]
