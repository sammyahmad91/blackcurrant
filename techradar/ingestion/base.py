"""Base ingestion source interface."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterator
from datetime import date
from typing import Any

from techradar.models.document import DocumentCreate


class BaseSource(ABC):
    """Abstract base for ingestion sources."""

    def __init__(self, config: dict[str, Any]):
        self.config = config
        self.source_name = config["source"]

    @abstractmethod
    def fetch(
        self,
        start_date: date | None = None,
        end_date: date | None = None,
        max_documents: int | None = None,
    ) -> Iterator[DocumentCreate]:
        """Yield documents from the source."""
        ...

    def get_bucket(self, query_config: dict[str, Any] | None = None) -> str:
        if query_config and query_config.get("kb_bucket"):
            return query_config["kb_bucket"]
        return self.config.get("kb_bucket", "research")

    def get_document_type(self) -> str:
        return self.config.get("document_type", "unknown")

    def get_domain_tags(self) -> list[str]:
        return self.config.get("domain_tags", [])
