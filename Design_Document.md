# TechRadar Agent — Design Document

## Architecture

```bash
Sources (ArXiv, FERC, GitHub, OSTI)
  → Ingestion pipeline (YAML configs, idempotent dedup, stale detection, logging)
  → SQLite metadata + Qdrant vectors (BGE-small + cross-encoder rerank)
  → MCP tools (kb_search, get_document, kb_status)
  → Research Agent
      → Query decomposition → bucket routing → iterative retrieval
      → Ollama LLM synthesis
      → Wikipedia web fallback when KB confidence < threshold
```

**Stack:** Python 3.12, Pydantic, SQLite, Qdrant (local), sentence-transformers, Ollama (`llama3.2`), MCP Python SDK.

## Verticals (KB buckets)

| Bucket | Content | Sources |
|--------|---------|---------|
| `research` | Academic literature, DOE/NREL reports | ArXiv, OSTI |
| `regulatory` | FERC orders and filings | FERC |
| `practitioner` | Open-source tools and READMEs | GitHub |

Three verticals, four sources — exceeds the assessment minimum of two verticals and three sources.

## Idempotency

1. **Natural key** (`canonical_url#version`) + **SHA256** content hash for same-source re-fetch
2. **Cross-source dedup** (in order): DOI → ArXiv ID → title+abstract similarity (≥0.92)
3. Re-running unchanged upstream → zero new records

Ingestion logs per run: `fetched`, `new`, `updated`, `skipped`, `failed`.

## Storage policy

| Mode | Applied to | Rationale |
|------|-----------|-----------|
| **FULL_TEXT** | ArXiv cs.DC/cs.LG/eess.SY (LaTeX tarball extracted), GitHub with README | Method sections and README carry retrieval signal |
| **ABSTRACT_ONLY** | Other ArXiv, FERC, OSTI, GitHub without README | Size vs. signal tradeoff |
| **LINK_ONLY** | Reserved for attachment-only regulatory docs | Metadata-only when body unavailable |

ArXiv full-text fetch extracts `.tex` files from the e-print tarball and rejects binary garbage (raw tarball bytes are not indexed).

## KB vs Web

**Hybrid approach (KB-first):**

1. Retrieve from KB with bucket-scoped pre-filter
2. Compute average reranker confidence (cross-encoder logits normalized via sigmoid to 0–1)
3. If confidence < **0.55** or fewer than **3** results → Wikipedia search fallback
4. Log `resolution_path` on every brief: `kb_only`, `kb_then_web`, `web_only`, `kb_only_web_failed`, `no_results`

| | KB | Web fallback |
|--|-----|-------------|
| Latency | Low | Higher |
| Provenance | Controlled, citable | Wikipedia only |
| Coverage | Bounded to ingested corpus | Broader background context |

**Tradeoff:** KB gives authoritative, domain-controlled citations; web fills gaps when the corpus is thin or confidence is low, at the cost of weaker provenance.

## RAG

- **Embeddings:** BAAI/bge-small-en-v1.5 (384-dim)
- **Chunking:** 512 tokens, 100 overlap (tiktoken `cl100k_base`)
- **Retrieval:** metadata pre-filter → dense vector search → cross-encoder rerank (`ms-marco-MiniLM-L-6-v2`)
- **Filtering:** bucket, source, and staleness are Qdrant payload fields filtered **before** the vector scan; publication date is pre-filtered in SQLite
- **Freshness:** `last_checked_date` and stale flags surfaced on every retrieval result and MCP response

## Research agent

Multi-step flow:

1. **Query decomposition** — split on conjunctions (`and`, `versus`, `vs`)
2. **Bucket routing** — keyword scoring against `research` / `regulatory` / `practitioner`
3. **Iterative retrieval** — up to 3 rounds with follow-up queries when expected sources are missing
4. **Ollama synthesis** — structured JSON brief from retrieved evidence only
5. **Output sections:** Key Findings, Evidence, Citations, Confidence, Regulatory Conflicts, Knowledge Gaps, Follow-up Questions, Stale Citation Warnings

Requires local Ollama with `llama3.2` pulled. Use the official Ollama macOS app (`brew install --cask ollama`); the Homebrew formula alone may lack `llama-server` for GGUF models.

## MCP server

Tools exposed via `.claude/mcp.json`:

| Tool | Purpose |
|------|---------|
| `kb_search` | Semantic search with bucket/date/stale filters; returns freshness timestamps |
| `get_document` | Full document metadata by ID |
| `kb_status` | Corpus counts by bucket and source, chunk count, stale count |

Lazy model loading keeps startup under 2 seconds.

## Stale detection

- **Superseded:** New version of same DOI/ArXiv base ID/docket ingested
- **Deprecated:** Source URL returns 404/410/451 (sampled check post-ingestion)
- **Expired:** Optional `effective_until` date; FERC orders parsed best-effort from text

Stale marking updates both SQLite and Qdrant payloads so `exclude_stale` filters never resurface flagged documents.

## Evaluation harness

Metrics (`make evaluate`):

| Metric | What it measures |
|--------|-----------------|
| Retrieval Precision | Keyword overlap in top-10 hits |
| Citation Accuracy | Hits from expected authoritative sources |
| Stale Citation Rate | Fraction of stale docs in results |
| Cross-Bucket Coverage | Multi-vertical query bucket coverage |

Five fixed eval queries span all three buckets. Report written to `Evaluation_Report.md`.

## Fragile parts

1. **Corpus scale** — assessment target is 50k documents; reaching it requires multi-day real API backfill (`make ingest-arxiv MAX_DOCS=5000 START_DATE=2020-01-01`, etc.). Current dev corpus is smaller.
2. **FERC eLibrary** — no stable public API; HTML scraping may break
3. **OSTI API** — may be unreachable outside US networks (connect timeout); requires VPN in some regions
4. **ArXiv rate limits** — 3s delay between pages; large backfills are slow
5. **GitHub rate limits** — `GITHUB_TOKEN` required for scale
6. **Ollama dependency** — agent synthesis requires local `ollama serve` + model pull
7. **Title/abstract dedup** — O(n) full-table scan when no DOI/ArXiv ID; needs LSH at 50k scale
8. **Small-corpus retrieval** — semantic search over ~100 docs produces tangentially related hits; brief quality depends on ingestion breadth

## AI tooling

Cursor/Claude were used for implementation scaffolding. Architecture decisions, eval interpretation, and submission docs are human-reviewed.

## Future improvements

- NERC and IEA source adapters
- BM25 hybrid retrieval
- Incremental ArXiv OAI-PMH
- Human-labeled eval set for precision@k
- Scheduled ingestion cron
- Qdrant server mode for concurrent MCP + agent access

## Self-assessment

**Most satisfied:** Pipeline idempotency, three-bucket pre-filter retrieval, MCP tool surface, eval harness with honest interpretation, real-API-only ingestion (no synthetic seed data).

**Least satisfied:** Corpus scale vs. 50k target; FERC/OSTI ingestion reliability
