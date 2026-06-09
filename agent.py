#!/usr/bin/env python3
"""TechRadar research agent CLI."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from techradar.agent.research_agent import ResearchAgent
from techradar.services import close_stores, get_retriever
from techradar.utils.logging import setup_logging, get_logger

logger = get_logger(__name__)


def main():
    parser = argparse.ArgumentParser(description="TechRadar Agent — Research Agent")
    parser.add_argument("query", nargs="?", help="Research query")
    parser.add_argument("--output", "-o", type=str, help="Output markdown file path")
    parser.add_argument("--json", action="store_true", help="Output as JSON")
    parser.add_argument("--log-level", default="INFO")
    args = parser.parse_args()

    setup_logging(args.log_level)

    if not args.query:
        parser.error("query is required")

    retriever = get_retriever()
    agent = ResearchAgent(retriever)

    try:
        logger.info("Research started: %s", args.query)
        brief = agent.research(args.query)

        if args.json:
            output = json.dumps(brief.model_dump(mode="json"), indent=2, default=str)
            print(output)
        else:
            markdown = agent.format_brief_markdown(brief)
            print(markdown)
            if args.output:
                Path(args.output).write_text(markdown)
    finally:
        close_stores()

    return 0


if __name__ == "__main__":
    sys.exit(main())
