"""Multi-step research agent with Ollama synthesis and KB/web hybrid."""

from __future__ import annotations

import re
from typing import Any

from techradar.agent.llm import OllamaClient
from techradar.agent.web_search import search_wikipedia
from techradar.config import load_settings
from techradar.models.document import ResearchBrief, RetrievalResult, SearchFilters
from techradar.retrieval.retriever import Retriever
from techradar.utils.logging import get_logger

logger = get_logger(__name__)

BUCKET_KEYWORDS = {
    "research": ["arxiv", "paper", "study", "osti", "nrel", "doi", "machine learning", "forecast"],
    "regulatory": ["ferc", "nerc", "regulatory", "docket", "order", "compliance", "standard", "iea"],
    "practitioner": ["github", "repository", "open source", "tool", "release", "mlops", "deployment"],
}


class ResearchAgent:
    def __init__(self, retriever: Retriever, llm: OllamaClient | None = None):
        self.retriever = retriever
        self.settings = load_settings()
        self.llm = llm or OllamaClient()

    def research(self, query: str, max_iterations: int = 3) -> ResearchBrief:
        sub_queries = self._decompose(query)
        all_results: list[RetrievalResult] = []
        seen: set[str] = set()

        for iteration in range(max_iterations):
            queries = sub_queries if iteration == 0 else self._followups(query, all_results)
            for sq in queries:
                bucket = self._route_bucket(sq)
                filters = SearchFilters(buckets=[bucket] if bucket else None, exclude_stale=True)
                for r in self.retriever.search(sq, filters=filters, top_k=5):
                    if r.chunk_id not in seen:
                        seen.add(r.chunk_id)
                        all_results.append(r)

        kb_confidence = self.retriever.avg_confidence(all_results)
        resolution_path = "kb_only"
        web_evidence: list[dict] = []

        threshold = self.settings.retrieval.kb_confidence_threshold
        needs_web = kb_confidence < threshold or len(all_results) < 3
        if self.settings.agent.web_fallback_enabled and needs_web:
            web_evidence = search_wikipedia(query)
            if web_evidence and all_results:
                resolution_path = "kb_then_web"
            elif web_evidence:
                resolution_path = "web_only"
            elif all_results:
                resolution_path = "kb_only_web_failed"
            else:
                resolution_path = "no_results"

        logger.info("Resolution path=%s kb_confidence=%.3f", resolution_path, kb_confidence)
        return self._synthesize(query, all_results, web_evidence, kb_confidence, resolution_path)

    def _decompose(self, query: str) -> list[str]:
        parts = re.split(r"\b(and|versus|vs\.?|between)\b", query, flags=re.I)
        sub = [p.strip() for p in parts if p.strip() and not re.match(r"and|versus|vs\.?|between", p.strip(), re.I)]
        return list(dict.fromkeys([query] + sub))[:5]

    def _route_bucket(self, query: str) -> str | None:
        q = query.lower()
        scores = {b: sum(1 for kw in kws if kw in q) for b, kws in BUCKET_KEYWORDS.items()}
        best = max(scores, key=scores.get)
        return best if scores[best] > 0 else None

    def _followups(self, query: str, results: list[RetrievalResult]) -> list[str]:
        sources = {r.source for r in results}
        followups = []
        if "ferc" not in sources:
            followups.append(f"FERC regulatory requirements for {query}")
        if "arxiv" not in sources and "osti" not in sources:
            followups.append(f"research literature on {query}")
        if "github" not in sources:
            followups.append(f"open source tools for {query}")
        return followups[:2]

    def _synthesize(
        self,
        query: str,
        results: list[RetrievalResult],
        web_evidence: list[dict],
        kb_confidence: float,
        resolution_path: str,
    ) -> ResearchBrief:
        context = self._build_context(results, web_evidence)
        stale_ids = [r.document_id for r in results if r.is_stale]

        system = (
            "You are a domain expert in energy systems and AI infrastructure. "
            "Produce a structured JSON research brief from the provided evidence only. "
            "Flag stale regulatory citations. Identify regulatory conflicts between sources."
        )
        prompt = f"""Query: {query}

Evidence:
{context}

Stale document IDs: {stale_ids}

Return JSON with keys:
key_findings (list of strings),
regulatory_conflicts (list of strings),
knowledge_gaps (list of strings),
follow_up_questions (list of strings),
confidence (float 0-1)"""

        try:
            parsed = self.llm.generate_json(prompt, system=system)
        except Exception as e:
            logger.error("LLM synthesis failed: %s", e)
            raise

        citations = self._citations(results)
        if web_evidence:
            citations.extend({
                "id": f"web-{i}",
                "title": w["title"],
                "url": w["url"],
                "source": "wikipedia",
                "is_stale": False,
            } for i, w in enumerate(web_evidence))

        return ResearchBrief(
            query=query,
            key_findings=parsed.get("key_findings", []),
            evidence=[self._evidence_item(r) for r in results[:8]],
            citations=citations,
            confidence=float(parsed.get("confidence", kb_confidence)),
            regulatory_conflicts=parsed.get("regulatory_conflicts", []),
            knowledge_gaps=parsed.get("knowledge_gaps", []),
            follow_up_questions=parsed.get("follow_up_questions", []),
            stale_citations=stale_ids,
            resolution_path=resolution_path,
        )

    def _build_context(self, results: list[RetrievalResult], web: list[dict]) -> str:
        lines = []
        for i, r in enumerate(results[:10], 1):
            stale = " [STALE]" if r.is_stale else ""
            lines.append(
                f"[{i}] {r.title} ({r.source}/{r.kb_bucket}){stale}\n{r.text[:600]}\nURL: {r.canonical_url}"
            )
        for i, w in enumerate(web, len(lines) + 1):
            lines.append(f"[web-{i}] {w['title']}\n{w['excerpt']}\nURL: {w['url']}")
        return "\n\n".join(lines)

    def _evidence_item(self, r: RetrievalResult) -> dict[str, Any]:
        return {
            "document_id": r.document_id,
            "source": r.source,
            "bucket": r.kb_bucket,
            "excerpt": r.text[:500],
            "relevance_score": r.rerank_score or r.score,
            "is_stale": r.is_stale,
            "freshness": r.freshness_timestamp.isoformat() if r.freshness_timestamp else None,
        }

    def _citations(self, results: list[RetrievalResult]) -> list[dict]:
        seen, citations = set(), []
        for r in results:
            if r.document_id in seen:
                continue
            seen.add(r.document_id)
            citations.append({
                "id": r.document_id,
                "title": r.title,
                "url": r.canonical_url,
                "source": r.source,
                "bucket": r.kb_bucket,
                "is_stale": r.is_stale,
                "stale_reason": r.stale_reason,
            })
        return citations

    def format_brief_markdown(self, brief: ResearchBrief) -> str:
        lines = [
            f"# Research Brief: {brief.query}",
            f"\n*Generated: {brief.generated_at.isoformat()}*",
            f"*Confidence: {brief.confidence:.0%}*",
            f"*Resolution: {brief.resolution_path}*\n",
            "## Key Findings",
        ]
        for i, f in enumerate(brief.key_findings, 1):
            lines.append(f"{i}. {f}")

        lines.append("\n## Evidence")
        for ev in brief.evidence[:5]:
            stale = " [STALE]" if ev.get("is_stale") else ""
            lines.append(f"- **[{ev['source']}/{ev['bucket']}]** (score: {ev['relevance_score']:.3f}){stale}")
            lines.append(f"  > {ev['excerpt'][:200]}...")

        lines.append("\n## Citations")
        for c in brief.citations:
            stale = " **[STALE]**" if c.get("is_stale") else ""
            lines.append(f"- [{c['title']}]({c['url']}) — {c['source']}{stale}")

        if brief.regulatory_conflicts:
            lines.append("\n## Regulatory Conflicts")
            for c in brief.regulatory_conflicts:
                lines.append(f"- {c}")

        if brief.knowledge_gaps:
            lines.append("\n## Knowledge Gaps")
            for g in brief.knowledge_gaps:
                lines.append(f"- {g}")

        lines.append("\n## Follow-up Questions")
        for q in brief.follow_up_questions:
            lines.append(f"- {q}")

        if brief.stale_citations:
            lines.append("\n## Stale Citation Warnings")
            for sid in brief.stale_citations:
                lines.append(f"- Document `{sid}` is flagged as stale")

        return "\n".join(lines)
