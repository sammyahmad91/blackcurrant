"""DOE OSTI technical report ingestion."""

from __future__ import annotations

import time
from collections.abc import Iterator
from datetime import date, datetime
from typing import Any

import httpx

from techradar.ingestion.base import BaseSource
from techradar.models.document import DocumentCreate, StorageMode
from techradar.utils.logging import get_logger

logger = get_logger(__name__)

USER_AGENT = "TechRadarAgent/1.0 (research; +https://github.com/techradar-agent)"
TIMEOUT = httpx.Timeout(connect=60.0, read=120.0, write=30.0, pool=30.0)
MAX_RETRIES = 3


class OSTISource(BaseSource):
    def fetch(
        self,
        start_date: date | None = None,
        end_date: date | None = None,
        max_documents: int | None = None,
    ) -> Iterator[DocumentCreate]:
        api = self.config["api"]
        fetched = 0
        headers = {"User-Agent": USER_AGENT}

        with httpx.Client(timeout=TIMEOUT, headers=headers, follow_redirects=True) as client:
            for query_cfg in self.config["search_queries"]:
                page = 1
                while True:
                    if max_documents and fetched >= max_documents:
                        return

                    params: dict[str, Any] = {
                        "q": query_cfg["query"],
                        "rows": api["page_size"],
                        "page": page,
                    }
                    if start_date:
                        params["publication_date_start"] = _osti_date(start_date)
                    if end_date:
                        params["publication_date_end"] = _osti_date(end_date)

                    data = self._fetch_page(client, api["base_url"], params)
                    records = data if isinstance(data, list) else data.get("records", data.get("data", []))
                    if not records:
                        break

                    for record in records:
                        if max_documents and fetched >= max_documents:
                            return
                        doc = self._to_document(record)
                        if doc:
                            yield doc
                            fetched += 1

                    if len(records) < api["page_size"]:
                        break
                    page += 1
                    time.sleep(api["delay_seconds"])

    def _fetch_page(self, client: httpx.Client, url: str, params: dict[str, Any]) -> Any:
        last_error: Exception | None = None
        for attempt in range(1, MAX_RETRIES + 1):
            try:
                resp = client.get(url, params=params)
                resp.raise_for_status()
                return resp.json()
            except httpx.ConnectTimeout as e:
                last_error = e
                logger.warning("OSTI connect timeout (attempt %d/%d)", attempt, MAX_RETRIES)
            except httpx.ConnectError as e:
                last_error = e
                logger.warning("OSTI connection failed (attempt %d/%d): %s", attempt, MAX_RETRIES, e)

            if attempt < MAX_RETRIES:
                time.sleep(2 ** (attempt - 1))

        raise RuntimeError(
            "Cannot reach www.osti.gov — the DOE OSTI API timed out. "
            "This is usually a network/firewall issue (OSTI often requires a US-based "
            "connection). Test with: curl 'https://www.osti.gov/api/v1/records?rows=1'. "
            "Try a US VPN or ingest arxiv/github/ferc instead."
        ) from last_error

    def _to_document(self, record: dict[str, Any]) -> DocumentCreate | None:
        title = record.get("title") or record.get("title_display")
        if not title:
            return None

        osti_id = str(record.get("osti_id") or record.get("id") or "")
        doi = record.get("doi")
        url = record.get("url") or record.get("link")
        if not url:
            for link in record.get("links") or []:
                if link.get("rel") == "citation" and link.get("href"):
                    url = link["href"]
                    break
        if not url and osti_id:
            url = f"https://www.osti.gov/biblio/{osti_id}"

        abstract = record.get("description") or record.get("abstract")

        pub_date = None
        for field in ("publication_date", "date", "posted_date"):
            if record.get(field):
                try:
                    pub_date = datetime.fromisoformat(str(record[field]).replace("Z", "+00:00")[:10]).date()
                    break
                except ValueError:
                    pass

        return DocumentCreate(
            canonical_url=url,
            source="osti",
            document_type=self.get_document_type(),
            kb_bucket=self.get_bucket(),
            title=title,
            abstract=abstract,
            domain_tags=self.get_domain_tags(),
            publication_date=pub_date,
            doi=doi,
            osti_id=osti_id or None,
            version="v1",
            storage_mode=StorageMode.ABSTRACT_ONLY,
        )


def _osti_date(d: date) -> str:
    """OSTI API expects MM/DD/YYYY."""
    return d.strftime("%m/%d/%Y")
