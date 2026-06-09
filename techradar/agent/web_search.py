"""Wikipedia web fallback when KB confidence is low."""

from __future__ import annotations

import httpx

from techradar.utils.logging import get_logger

logger = get_logger(__name__)

WIKI_API = "https://en.wikipedia.org/w/api.php"
USER_AGENT = "TechRadarAgent/1.0 (https://github.com/techradar-agent; research@local)"


def search_wikipedia(query: str, limit: int = 3) -> list[dict]:
    """Search Wikipedia. Returns empty list on failure (never raises)."""
    params = {
        "action": "query",
        "list": "search",
        "srsearch": query,
        "srlimit": limit,
        "format": "json",
    }
    headers = {"User-Agent": USER_AGENT}

    try:
        with httpx.Client(timeout=15, headers=headers) as client:
            resp = client.get(WIKI_API, params=params)
            resp.raise_for_status()
            items = resp.json().get("query", {}).get("search", [])
    except httpx.HTTPError as e:
        logger.warning("Wikipedia fallback failed: %s", e)
        return []

    results = []
    for item in items:
        title = item.get("title", "")
        results.append({
            "title": title,
            "url": f"https://en.wikipedia.org/wiki/{title.replace(' ', '_')}",
            "excerpt": item.get("snippet", ""),
            "source": "wikipedia",
            "bucket": "web",
        })

    logger.info("Web fallback returned %d results for: %s", len(results), query)
    return results
