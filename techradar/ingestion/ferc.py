"""FERC regulatory document ingestion via eLibrary web API."""

from __future__ import annotations

import json
import os
import re
import time
from collections.abc import Iterator
from datetime import date, datetime
from typing import Any

import httpx

from techradar.ingestion.base import BaseSource
from techradar.models.document import DocumentCreate, StorageMode
from techradar.utils.logging import get_logger

logger = get_logger(__name__)

DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)
DOCINFO_URL = "https://elibrary.ferc.gov/eLibrary/docinfo?accession={accession}"
MAX_RETRIES = 3


def _user_agent() -> str:
    """Use explicit UA when set; ignore empty TECHRADAR_USER_AGENT from Makefile."""
    return os.environ.get("TECHRADAR_USER_AGENT", "").strip() or DEFAULT_USER_AGENT


class FERCSource(BaseSource):
    def fetch(
        self,
        start_date: date | None = None,
        end_date: date | None = None,
        max_documents: int | None = None,
    ) -> Iterator[DocumentCreate]:
        api = self.config["api"]
        fetched = 0
        delay = api["delay_seconds"]
        headers = {
            "User-Agent": _user_agent(),
            "Accept": "application/json",
            "Content-Type": "application/json",
        }

        with httpx.Client(timeout=60, follow_redirects=True, headers=headers) as client:
            for term_cfg in self.config["search_terms"]:
                for doc in self._search_elibrary(client, api, term_cfg, start_date, end_date):
                    if max_documents and fetched >= max_documents:
                        return
                    yield doc
                    fetched += 1
                    time.sleep(delay)

    def _search_elibrary(
        self,
        client: httpx.Client,
        api: dict[str, Any],
        term_cfg: dict[str, str],
        start_date: date | None,
        end_date: date | None,
    ) -> Iterator[DocumentCreate]:
        page = 1
        page_size = api.get("page_size", 50)
        url = api.get("search_api_url", "https://elibrary.ferc.gov/eLibrarywebapi/api/Search/AdvancedSearch")
        seen_accessions: set[str] = set()

        while True:
            payload = {
                "searchText": term_cfg["query"],
                "searchFullText": True,
                "searchDescription": True,
                "dateSearches": self._date_searches(start_date, end_date),
                "availability": None,
                "affiliations": [],
                "categories": [],
                "libraries": [],
                "accessionNumber": None,
                "eFiling": False,
                "docketSearches": [],
                "resultsPerPage": page_size,
                "curPage": page,
                "classTypes": [],
                "sortBy": "",
                "groupBy": "NONE",
                "idolResultID": "",
                "allDates": start_date is None and end_date is None,
            }

            data = self._post_search(client, url, payload, term_cfg["query"])
            if data is None:
                return

            if not data.get("success", True) and data.get("errorMessage"):
                logger.warning("FERC search error for '%s': %s", term_cfg["query"], data["errorMessage"])
                return

            hits = data.get("searchHits") or []
            if not hits:
                break

            for hit in hits:
                doc = self._hit_to_document(hit)
                if not doc:
                    continue
                accession = hit.get("acesssionNumber") or hit.get("accessionNumber") or ""
                if accession and accession in seen_accessions:
                    continue
                if accession:
                    seen_accessions.add(accession)
                yield doc

            total = data.get("totalHits") or data.get("numHits") or 0
            if page * page_size >= total or len(hits) < page_size:
                break
            page += 1
            time.sleep(api.get("delay_seconds", 2.0))

    def _post_search(
        self,
        client: httpx.Client,
        url: str,
        payload: dict[str, Any],
        query: str,
    ) -> dict[str, Any] | None:
        last_error: Exception | None = None
        for attempt in range(1, MAX_RETRIES + 1):
            try:
                resp = client.post(url, json=payload)
                resp.raise_for_status()
                if not resp.content or not resp.content.strip():
                    raise ValueError(f"empty response body (HTTP {resp.status_code})")
                return json.loads(resp.content)
            except (httpx.HTTPError, json.JSONDecodeError, ValueError) as e:
                last_error = e
                logger.warning(
                    "FERC eLibrary search attempt %d/%d failed for '%s': %s",
                    attempt,
                    MAX_RETRIES,
                    query,
                    e,
                )
                if attempt < MAX_RETRIES:
                    time.sleep(2 ** attempt)

        logger.error("FERC eLibrary search failed for '%s' after %d attempts: %s", query, MAX_RETRIES, last_error)
        return None

    def _hit_to_document(self, hit: dict[str, Any]) -> DocumentCreate | None:
        description = (hit.get("description") or "").strip()
        if not description:
            return None

        accession = hit.get("acesssionNumber") or hit.get("accessionNumber") or ""
        if not accession:
            return None

        dockets = hit.get("docketNumbers") or []
        docket = dockets[0] if dockets else None
        pub_date = self._parse_ferc_date(hit.get("issuedDate") or hit.get("filedDate") or hit.get("postedDate"))
        class_label = ""
        if hit.get("classTypes"):
            ct = hit["classTypes"][0]
            class_label = f"{ct.get('documentClass', '')} / {ct.get('documentType', '')}".strip(" /")

        title = description if len(description) <= 200 else description[:197] + "..."
        abstract_parts = [description]
        if class_label:
            abstract_parts.append(f"Classification: {class_label}")
        if hit.get("libraries"):
            abstract_parts.append(f"Libraries: {', '.join(hit['libraries'])}")
        if docket:
            abstract_parts.append(f"Docket: {docket}")

        return DocumentCreate(
            canonical_url=DOCINFO_URL.format(accession=accession),
            source="ferc",
            document_type=self.get_document_type(),
            kb_bucket=self.get_bucket(),
            title=title,
            abstract="\n\n".join(abstract_parts),
            domain_tags=self.get_domain_tags(),
            publication_date=pub_date,
            effective_until=self._extract_effective_until(description),
            docket_number=docket,
            version=accession,
            storage_mode=StorageMode.ABSTRACT_ONLY,
        )

    def _date_searches(self, start_date: date | None, end_date: date | None) -> list[dict[str, str]]:
        if start_date is None and end_date is None:
            return []
        return [{
            "dateType": "filed_date",
            "startDate": start_date.strftime("%m-%d-%Y") if start_date else "01-01-1960",
            "endDate": end_date.strftime("%m-%d-%Y") if end_date else datetime.now().strftime("%m-%d-%Y"),
        }]

    def _parse_ferc_date(self, raw: str | None) -> date | None:
        if not raw:
            return None
        for fmt in ("%m/%d/%Y", "%m-%d-%Y"):
            try:
                return datetime.strptime(raw.strip(), fmt).date()
            except ValueError:
                continue
        return None

    def _extract_effective_until(self, text: str) -> date | None:
        match = re.search(
            r"(?:expires?|effective\s+(?:until|through)|sunset(?:\s+date)?)\s*:?\s*"
            r"([A-Z][a-z]+ \d{1,2}, \d{4}|\d{1,2}/\d{1,2}/\d{4})",
            text,
            re.I,
        )
        if not match:
            return None
        raw = match.group(1)
        for fmt in ("%B %d, %Y", "%m/%d/%Y"):
            try:
                return datetime.strptime(raw, fmt).date()
            except ValueError:
                continue
        return None
