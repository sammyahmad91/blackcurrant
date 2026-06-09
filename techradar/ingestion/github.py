"""GitHub repository ingestion."""

from __future__ import annotations

import base64
import os
import time
from collections.abc import Iterator
from datetime import date, datetime

import httpx

from techradar.ingestion.base import BaseSource
from techradar.models.document import DocumentCreate, StorageMode
from techradar.utils.logging import get_logger

logger = get_logger(__name__)


class GitHubSource(BaseSource):
    def fetch(
        self,
        start_date: date | None = None,
        end_date: date | None = None,
        max_documents: int | None = None,
    ) -> Iterator[DocumentCreate]:
        api = self.config["api"]
        token = os.environ.get(api.get("auth_env_var", "GITHUB_TOKEN"), "")
        headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        else:
            logger.warning("GITHUB_TOKEN not set; rate limits will restrict ingestion volume")

        fetched = 0
        for query_cfg in self.config["search_queries"]:
            page = 1
            while True:
                if max_documents and fetched >= max_documents:
                    return

                params = {
                    "q": query_cfg["query"],
                    "sort": query_cfg.get("sort", "updated"),
                    "order": query_cfg.get("order", "desc"),
                    "per_page": api["per_page"],
                    "page": page,
                }

                with httpx.Client(timeout=30, headers=headers) as client:
                    resp = client.get(f"{api['base_url']}{api['search_endpoint']}", params=params)
                    if resp.status_code == 403:
                        raise RuntimeError(
                            "GitHub API rate limited. Set GITHUB_TOKEN and retry later."
                        )
                    resp.raise_for_status()
                    items = resp.json().get("items", [])

                if not items:
                    break

                for repo in items:
                    if max_documents and fetched >= max_documents:
                        return

                    pub_date = None
                    if repo.get("pushed_at"):
                        try:
                            pub_date = datetime.fromisoformat(repo["pushed_at"].replace("Z", "+00:00")).date()
                        except ValueError:
                            pass

                    if start_date and pub_date and pub_date < start_date:
                        continue
                    if end_date and pub_date and pub_date > end_date:
                        continue

                    readme = self._fetch_readme(repo, headers, api["base_url"])
                    yield self._to_document(repo, readme, pub_date)
                    fetched += 1

                if len(items) < api["per_page"]:
                    break
                page += 1
                time.sleep(api["delay_seconds"])

    def _fetch_readme(self, repo: dict, headers: dict, base_url: str) -> str | None:
        owner, name = repo["owner"]["login"], repo["name"]
        max_chars = self.config["storage_policy"]["max_readme_chars"]
        url = f"{base_url}/repos/{owner}/{name}/readme"

        with httpx.Client(timeout=15, headers=headers) as client:
            resp = client.get(url)
            if resp.status_code != 200:
                return None
            content = base64.b64decode(resp.json().get("content", "")).decode("utf-8", errors="replace")
            return content[:max_chars]

    def _to_document(self, repo: dict, readme: str | None, pub_date: date | None) -> DocumentCreate:
        storage_mode = StorageMode.FULL_TEXT if readme else StorageMode.ABSTRACT_ONLY
        return DocumentCreate(
            canonical_url=repo["html_url"],
            source="github",
            document_type=self.get_document_type(),
            kb_bucket=self.get_bucket(),
            title=repo["full_name"],
            abstract=repo.get("description"),
            full_text=readme,
            domain_tags=self.get_domain_tags() + (repo.get("topics") or [])[:5],
            publication_date=pub_date,
            version=repo.get("default_branch", "main"),
            storage_mode=storage_mode,
        )
