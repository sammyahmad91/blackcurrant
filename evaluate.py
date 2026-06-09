#!/usr/bin/env python3
"""TechRadar evaluation harness CLI."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from techradar.evaluation.harness import EvaluationHarness
from techradar.services import close_stores, get_retriever
from techradar.utils.logging import setup_logging

PROJECT_ROOT = Path(__file__).resolve().parent


def main():
    parser = argparse.ArgumentParser(description="TechRadar Agent — Evaluation Harness")
    parser.add_argument("--output", "-o", type=str, default=str(PROJECT_ROOT / "data" / "evaluation_results.json"))
    parser.add_argument("--report", "-r", type=str, default=str(PROJECT_ROOT / "Evaluation_Report.md"))
    parser.add_argument("--log-level", default="INFO")
    args = parser.parse_args()

    setup_logging(args.log_level)

    retriever = get_retriever()
    harness = EvaluationHarness(retriever)

    try:
        results = harness.run(output_path=Path(args.output))
        report_md = harness.generate_report_markdown(results)
        Path(args.report).write_text(report_md)

        print(json.dumps(results["metrics"], indent=2))
        print(f"\nReport written to: {args.report}")
    finally:
        close_stores()

    return 0


if __name__ == "__main__":
    sys.exit(main())
