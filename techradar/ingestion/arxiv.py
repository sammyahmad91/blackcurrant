"""ArXiv ingestion via export API."""

from __future__ import annotations

import io
import re
import tarfile
import time
from collections.abc import Iterator
from datetime import date, datetime
from typing import Any
from xml.etree import ElementTree

import httpx

from techradar.ingestion.base import BaseSource
from techradar.models.document import DocumentCreate, StorageMode
from techradar.utils.logging import get_logger

logger = get_logger(__name__)
ARXIV_NS = {"atom": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom"}


class ArxivSource(BaseSource):
    def fetch(
        self,
        start_date: date | None = None,
        end_date: date | None = None,
        max_documents: int | None = None,
    ) -> Iterator[DocumentCreate]:
        api = self.config["api"]
        page_size = api["page_size"]
        delay = api["delay_seconds"]
        fetched = 0

        for query_cfg in self.config["queries"]:
            search_query = query_cfg["search_query"]
            if start_date:
                end_str = (end_date or date.today()).strftime("%Y%m%d")
                search_query += f" AND submittedDate:[{start_date.strftime('%Y%m%d')} TO {end_str}]"

            start_index = 0
            while True:
                if max_documents and fetched >= max_documents:
                    return

                batch = min(page_size, max_documents - fetched) if max_documents else page_size
                params = {
                    "search_query": search_query,
                    "start": start_index,
                    "max_results": batch,
                    "sortBy": query_cfg.get("sort_by", "submittedDate"),
                    "sortOrder": query_cfg.get("sort_order", "descending"),
                }

                with httpx.Client(timeout=60, follow_redirects=True) as client:
                    resp = client.get(api["base_url"], params=params)
                    resp.raise_for_status()
                    entries = self._parse_feed(resp.text)

                if not entries:
                    break

                for entry in entries:
                    if max_documents and fetched >= max_documents:
                        return
                    doc = self._to_document(entry)
                    if doc:
                        yield doc
                        fetched += 1

                if len(entries) < batch:
                    break
                start_index += batch
                time.sleep(delay)

    def _parse_feed(self, xml_text: str) -> list[dict[str, Any]]:
        root = ElementTree.fromstring(xml_text)
        entries = []
        for el in root.findall("atom:entry", ARXIV_NS):
            entries.append({
                "id": self._text(el, "atom:id"),
                "title": self._text(el, "atom:title").replace("\n", " ").strip(),
                "summary": self._text(el, "atom:summary").replace("\n", " ").strip(),
                "published": self._text(el, "atom:published"),
                "categories": [c.get("term", "") for c in el.findall("atom:category", ARXIV_NS)],
                "doi": (el.find("arxiv:doi", ARXIV_NS).text if el.find("arxiv:doi", ARXIV_NS) is not None else None),
            })
        return entries

    def _text(self, el: ElementTree.Element, tag: str) -> str:
        child = el.find(tag, ARXIV_NS)
        return (child.text or "") if child is not None else ""

    def _to_document(self, entry: dict[str, Any]) -> DocumentCreate | None:
        match = re.search(r"arxiv\.org/abs/(.+)$", entry.get("id", ""))
        if not match:
            return None
        arxiv_id = match.group(1)
        version_match = re.search(r"v(\d+)$", arxiv_id)
        version = f"v{version_match.group(1)}" if version_match else "v1"

        pub_date = None
        if entry.get("published"):
            try:
                pub_date = datetime.fromisoformat(entry["published"].replace("Z", "+00:00")).date()
            except ValueError:
                pass

        full_text_cats = set(self.config.get("storage_policy", {}).get("full_text_categories", []))
        categories = entry.get("categories", [])
        storage_mode = StorageMode.FULL_TEXT if full_text_cats & set(categories) else StorageMode.ABSTRACT_ONLY

        full_text = None
        if storage_mode == StorageMode.FULL_TEXT:
            full_text = self._fetch_source_text(arxiv_id)

        return DocumentCreate(
            canonical_url=f"https://arxiv.org/abs/{arxiv_id}",
            source="arxiv",
            document_type=self.get_document_type(),
            kb_bucket=self.get_bucket(),
            title=entry["title"],
            abstract=entry.get("summary"),
            full_text=full_text,
            domain_tags=self.get_domain_tags() + categories[:5],
            publication_date=pub_date,
            arxiv_id=arxiv_id,
            doi=entry.get("doi"),
            version=version,
            storage_mode=storage_mode,
        )

    def _fetch_source_text(self, arxiv_id: str) -> str | None:
        """Fetch LaTeX source from ArXiv e-print tarball (best-effort)."""
        base_id = arxiv_id.split("v")[0]
        url = f"https://arxiv.org/e-print/{base_id}"
        try:
            with httpx.Client(timeout=30, follow_redirects=True) as client:
                resp = client.get(url)
                if resp.status_code != 200:
                    return None
                return self._extract_tex_text(resp.content)
        except httpx.HTTPError as e:
            logger.warning("ArXiv full-text fetch failed for %s: %s", arxiv_id, e)
            return None

    def _extract_tex_text(self, data: bytes) -> str | None:
        """Extract readable text from an ArXiv e-print archive or plain source."""
        if not data:
            return None

        text: str | None = None
        if data[:2] == b"\x1f\x8b" or data[257:262] == b"ustar":
            try:
                with tarfile.open(fileobj=io.BytesIO(data), mode="r:*") as tar:
                    parts = []
                    for member in tar.getmembers():
                        if not member.isfile() or not member.name.endswith(".tex"):
                            continue
                        extracted = tar.extractfile(member)
                        if not extracted:
                            continue
                        parts.append(extracted.read().decode("utf-8", errors="ignore"))
                    if parts:
                        text = "\n\n".join(parts)
            except (tarfile.TarError, OSError) as e:
                logger.warning("ArXiv archive extract failed: %s", e)
                return None
        else:
            text = data.decode("utf-8", errors="ignore")

        if not text or not self._is_readable_text(text):
            return None
        return text[:100_000]

    @staticmethod
    def _is_readable_text(text: str) -> bool:
        """Reject binary garbage: require mostly printable characters."""
        sample = text[:5000]
        if len(sample) < 50:
            return False
        printable = sum(1 for c in sample if c.isprintable() or c in "\n\r\t")
        return printable / len(sample) >= 0.85
