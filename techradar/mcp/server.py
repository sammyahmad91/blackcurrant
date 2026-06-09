"""TechRadar MCP server."""

from __future__ import annotations

import json
from datetime import date
from typing import Any

from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import TextContent, Tool

from techradar.config import BUCKET_IDS, load_settings, resolve_path
from techradar.models.document import SearchFilters
from techradar.storage.qdrant_store import QdrantStore
from techradar.storage.sqlite_store import SQLiteStore
from techradar.utils.logging import get_logger, setup_logging
from techradar.utils.time import now_utc

logger = get_logger(__name__)

_retriever = None
_sqlite: SQLiteStore | None = None
_qdrant: QdrantStore | None = None


def _get_stores() -> tuple[SQLiteStore, QdrantStore]:
    global _sqlite, _qdrant
    settings = load_settings()
    if _sqlite is None:
        _sqlite = SQLiteStore(resolve_path(settings.storage.sqlite_path))
    if _qdrant is None:
        _qdrant = QdrantStore(
            resolve_path(settings.storage.qdrant_path),
            settings.storage.collection_name,
            settings.embeddings.dimension,
        )
    return _sqlite, _qdrant


def _get_retriever():
    global _retriever
    if _retriever is None:
        from techradar.retrieval.retriever import Retriever
        sqlite, qdrant = _get_stores()
        _retriever = Retriever(sqlite, qdrant)
    return _retriever


def _wrap_response(data: dict[str, Any]) -> str:
    data["freshness_timestamp"] = now_utc().isoformat()
    return json.dumps(data, indent=2, default=str)


server = Server("techradar-agent")


@server.list_tools()
async def list_tools() -> list[Tool]:
    return [
        Tool(
            name="kb_search",
            description="Semantic search with optional bucket scoping, date filter, stale exclusion.",
            inputSchema={
                "type": "object",
                "properties": {
                    "query": {"type": "string"},
                    "buckets": {
                        "type": "array",
                        "items": {"type": "string", "enum": list(BUCKET_IDS)},
                        "description": "Scope to one or more KB buckets",
                    },
                    "date_filter": {
                        "type": "object",
                        "properties": {
                            "from": {"type": "string", "format": "date"},
                            "to": {"type": "string", "format": "date"},
                        },
                    },
                    "exclude_stale": {"type": "boolean", "default": True},
                },
                "required": ["query"],
            },
        ),
        Tool(
            name="get_document",
            description="Retrieve full document metadata and content by ID.",
            inputSchema={
                "type": "object",
                "properties": {"id": {"type": "string"}},
                "required": ["id"],
            },
        ),
        Tool(
            name="kb_status",
            description="Corpus health: counts by bucket/source, per-source last fetch, index freshness.",
            inputSchema={"type": "object", "properties": {}},
        ),
    ]


@server.call_tool()
async def call_tool(name: str, arguments: dict[str, Any]) -> list[TextContent]:
    handlers = {
        "kb_search": _handle_kb_search,
        "get_document": _handle_get_document,
        "kb_status": _handle_kb_status,
    }
    handler = handlers.get(name)
    if not handler:
        return [TextContent(type="text", text=json.dumps({"error": f"Unknown tool: {name}"}))]
    return [TextContent(type="text", text=handler(arguments))]


def _handle_kb_search(args: dict[str, Any]) -> str:
    date_filter = args.get("date_filter", {})
    filters = SearchFilters(
        buckets=args.get("buckets"),
        date_from=date.fromisoformat(date_filter["from"]) if date_filter.get("from") else None,
        date_to=date.fromisoformat(date_filter["to"]) if date_filter.get("to") else None,
        exclude_stale=args.get("exclude_stale", True),
    )
    results = _get_retriever().search(args["query"], filters=filters)
    return _wrap_response({
        "query": args["query"],
        "filters": filters.model_dump(),
        "num_results": len(results),
        "results": [r.model_dump() for r in results],
    })


def _handle_get_document(args: dict[str, Any]) -> str:
    doc = _get_stores()[0].get_document(args["id"])
    if not doc:
        return _wrap_response({"error": f"Document not found: {args['id']}"})
    return _wrap_response({"document": doc.model_dump()})


def _handle_kb_status(args: dict[str, Any]) -> str:
    sqlite, qdrant = _get_stores()
    status = sqlite.get_kb_status(chunk_count=qdrant.count_points())
    return _wrap_response(status.model_dump())


async def run_server():
    setup_logging()
    async with stdio_server() as (read_stream, write_stream):
        await server.run(read_stream, write_stream, server.create_initialization_options())


def main():
    import asyncio
    asyncio.run(run_server())


if __name__ == "__main__":
    main()
