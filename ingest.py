#!/usr/bin/env python3
"""TechRadar document ingestion CLI."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

from techradar.ingestion.pipeline import SOURCE_REGISTRY
from techradar.services import get_pipeline
from techradar.utils.logging import setup_logging, get_logger

logger = get_logger(__name__)


def main() -> int:
    parser = argparse.ArgumentParser(description="TechRadar Agent — Document Ingestion")
    parser.add_argument("--source", choices=list(SOURCE_REGISTRY.keys()))
    parser.add_argument("--all-sources", action="store_true", help="Run all configured sources")
    parser.add_argument("--start-date", type=str)
    parser.add_argument("--end-date", type=str)
    parser.add_argument("--max-documents", type=int)
    parser.add_argument("--stale-report", action="store_true")
    parser.add_argument("--skip-url-check", action="store_true")
    parser.add_argument("--reindex", action="store_true")
    parser.add_argument("--reindex-limit", type=int)
    parser.add_argument("--no-index", action="store_true")
    parser.add_argument("--log-level", default="INFO")
    parser.add_argument("--output", type=str)
    args = parser.parse_args()
    setup_logging(args.log_level)

    pipeline = get_pipeline()

    if args.stale_report:
        report = pipeline.run_stale_detection(check_urls=not args.skip_url_check)
        print(json.dumps(report.model_dump(mode="json"), indent=2, default=str))
        return 0

    if args.reindex:
        count = pipeline.reindex_all(limit=args.reindex_limit)
        print(f"Re-indexed {count} chunks")
        return 0

    if not args.source and not args.all_sources:
        parser.error("--source or --all-sources is required")

    start = date.fromisoformat(args.start_date) if args.start_date else None
    end = date.fromisoformat(args.end_date) if args.end_date else None

    if args.all_sources:
        results = pipeline.run_all_sources(start, end, args.max_documents, index=not args.no_index)
        report = pipeline.run_stale_detection(check_urls=not args.skip_url_check)
        print(json.dumps({
            "sources": {src: s.model_dump(mode="json") for src, s in results.items()},
            "stale_report": {"total_stale": report.total_stale},
        }, indent=2, default=str))
        return 0

    stats = pipeline.run(args.source, start, end, args.max_documents, index=not args.no_index)
    report = pipeline.run_stale_detection(check_urls=not args.skip_url_check)

    output = {
        "ingestion": stats.model_dump(mode="json"),
        "stale_report": {"total_stale": report.total_stale, "superseded": report.superseded, "deprecated": report.deprecated},
    }
    print(json.dumps(output, indent=2, default=str))
    if args.output:
        Path(args.output).write_text(json.dumps(output, indent=2, default=str))
    return 0 if stats.failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
