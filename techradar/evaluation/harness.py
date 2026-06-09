"""Evaluation harness."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from techradar.models.document import SearchFilters
from techradar.retrieval.retriever import Retriever
from techradar.utils.time import now_utc


EVAL_QUERIES = [
    {
        "query": "grid modernization machine learning forecasting",
        "buckets": ["research"],
        "relevant_keywords": ["grid", "forecast", "machine learning", "renewable", "power"],
        "expected_sources": ["arxiv", "osti"],
    },
    {
        "query": "GPU inference serving for ML models",
        "buckets": ["practitioner"],
        "relevant_keywords": ["inference", "gpu", "serving", "model", "deployment"],
        "expected_sources": ["github"],
    },
    {
        "query": "FERC transmission planning requirements",
        "buckets": ["regulatory"],
        "relevant_keywords": ["ferc", "transmission", "planning", "docket", "order"],
        "expected_sources": ["ferc"],
    },
    {
        "query": "MLOps pipeline for energy sector",
        "buckets": ["practitioner", "research"],
        "relevant_keywords": ["mlops", "pipeline", "energy", "deployment"],
        "expected_sources": ["github", "arxiv"],
    },
    {
        "query": "renewable energy integration regulatory compliance",
        "buckets": ["regulatory", "research"],
        "relevant_keywords": ["renewable", "integration", "regulatory", "compliance"],
        "expected_sources": ["ferc", "arxiv"],
    },
]


class EvaluationHarness:
    def __init__(self, retriever: Retriever):
        self.retriever = retriever

    def run(self, output_path: Path | None = None) -> dict[str, Any]:
        results = {
            "timestamp": now_utc().isoformat(),
            "metrics": {},
            "per_query": [],
            "interpretation": {},
        }

        precision, citation, stale, coverage = [], [], [], []

        for case in EVAL_QUERIES:
            pq = self._evaluate_query(case)
            results["per_query"].append(pq)
            precision.append(pq["retrieval_precision"])
            citation.append(pq["citation_accuracy"])
            stale.append(pq["stale_citation_rate"])
            coverage.append(pq["cross_bucket_coverage"])

        results["metrics"] = {
            "retrieval_precision": round(sum(precision) / len(precision), 4),
            "citation_accuracy": round(sum(citation) / len(citation), 4),
            "stale_citation_rate": round(sum(stale) / len(stale), 4),
            "cross_bucket_coverage": round(sum(coverage) / len(coverage), 4),
        }
        results["interpretation"] = self._interpret(results)

        if output_path:
            output_path.parent.mkdir(parents=True, exist_ok=True)
            output_path.write_text(json.dumps(results, indent=2))

        return results

    def _evaluate_query(self, case: dict) -> dict[str, Any]:
        filters = SearchFilters(buckets=case.get("buckets"), exclude_stale=True)
        hits = self.retriever.search(case["query"], filters=filters, top_k=10)

        keywords = case["relevant_keywords"]
        precision = (
            sum(1 for h in hits if any(k in h.text.lower() or k in h.title.lower() for k in keywords)) / len(hits)
            if hits else 0.0
        )
        expected = set(case.get("expected_sources", []))
        citation = sum(1 for h in hits if h.source in expected) / len(hits) if hits else 0.0
        stale_rate = sum(1 for h in hits if h.is_stale) / max(len(hits), 1)
        buckets_found = {h.kb_bucket for h in hits}
        coverage = len(buckets_found & set(case.get("buckets", []))) / max(len(case.get("buckets", [])), 1)

        return {
            "query": case["query"],
            "buckets": case.get("buckets"),
            "num_results": len(hits),
            "retrieval_precision": round(precision, 4),
            "citation_accuracy": round(citation, 4),
            "stale_citation_rate": round(stale_rate, 4),
            "cross_bucket_coverage": round(coverage, 4),
            "sources_found": list({h.source for h in hits}),
            "buckets_found": list(buckets_found),
        }

    def _interpret(self, results: dict) -> dict[str, Any]:
        m = results["metrics"]
        return {
            "retrieval_precision": self._precision_text(m["retrieval_precision"]),
            "citation_accuracy": self._citation_text(m["citation_accuracy"]),
            "stale_citation_rate": self._stale_text(m["stale_citation_rate"]),
            "cross_bucket_coverage": self._coverage_text(m["cross_bucket_coverage"]),
            "details": [
                f"Query '{pq['query']}': precision={pq['retrieval_precision']}, sources={pq['sources_found']}"
                for pq in results["per_query"]
            ],
        }

    def _precision_text(self, score: float) -> str:
        if score >= 0.8:
            return "Strong retrieval relevance."
        if score >= 0.5:
            return "Moderate relevance; tune chunking or expand corpus."
        return "Weak retrieval; check index coverage and bucket routing."

    def _citation_text(self, score: float) -> str:
        if score >= 0.7:
            return "Citations align with expected authoritative sources."
        return "Citation sources diverge from expected verticals; expand source ingestion."

    def _stale_text(self, score: float) -> str:
        if score <= 0.05:
            return "Stale exclusion is effective."
        return "Elevated stale citation rate; run stale detection and re-ingest."

    def _coverage_text(self, score: float) -> str:
        if score >= 0.8:
            return "Good cross-bucket coverage on multi-vertical queries."
        return "Limited cross-bucket coverage; verify multi-bucket retrieval."

    def generate_report_markdown(self, results: dict[str, Any]) -> str:
        m, interp = results["metrics"], results["interpretation"]
        lines = [
            "# TechRadar Agent — Evaluation Report",
            f"\n*Generated: {results['timestamp']}*\n",
            "| Metric | Score | Interpretation |",
            "|--------|-------|----------------|",
            f"| Retrieval Precision | {m['retrieval_precision']:.2%} | {interp['retrieval_precision']} |",
            f"| Citation Accuracy | {m['citation_accuracy']:.2%} | {interp['citation_accuracy']} |",
            f"| Stale Citation Rate | {m['stale_citation_rate']:.2%} | {interp['stale_citation_rate']} |",
            f"| Cross-Bucket Coverage | {m['cross_bucket_coverage']:.2%} | {interp['cross_bucket_coverage']} |",
            "\n## Per-Query Results\n",
        ]
        for pq in results["per_query"]:
            lines += [
                f"### {pq['query']}",
                f"- Buckets: {pq.get('buckets')}",
                f"- Precision: {pq['retrieval_precision']:.2%}",
                f"- Citation accuracy: {pq['citation_accuracy']:.2%}",
                f"- Sources: {', '.join(pq['sources_found']) or 'none'}",
                "",
            ]
        lines.append("## Interpretation")
        for d in interp.get("details", []):
            lines.append(f"- {d}")
        return "\n".join(lines)
