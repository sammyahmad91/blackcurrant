# TechRadar Agent — Evaluation Report

## Corpus at time of evaluation

| Metric | Value |
|--------|-------|
| Documents | 77 |
| Indexed chunks | 1,936 |
| Buckets | `research` (62), `practitioner` (15) |
| Sources ingested | ArXiv (62), GitHub (15) |
| Sources not yet ingested | FERC, OSTI |
| Stale documents | 0 |

Eval scores reflect retrieval over this corpus. Regulatory queries expecting FERC hits return empty until `make ingest-ferc` is run. OSTI requires network access to `www.osti.gov` (often blocked outside the US).

## Summary Metrics

| Metric | Score | Interpretation |
|--------|-------|----------------|
| Retrieval Precision | 80.00% | Strong keyword relevance on queries where corpus has matching sources. |
| Citation Accuracy | 80.00% | Citations align with expected authoritative sources when those sources are ingested. |
| Stale Citation Rate | 0.00% | Stale exclusion is effective. |
| Cross-Bucket Coverage | 70.00% | Multi-bucket queries partially covered; regulatory bucket empty in corpus. |

Aggregate scores are pulled down by the FERC query (zero results) but remain high because ArXiv and GitHub queries perform well on the ingested subset.

## Per-Query Results

### grid modernization machine learning forecasting

- Buckets: `research`
- Results: 10
- Precision: 100.00%
- Citation Accuracy: 100.00%
- Sources: arxiv

ArXiv research papers match forecasting/grid keywords. Expected behavior with research corpus present.

### GPU inference serving for ML models

- Buckets: `practitioner`
- Results: 10
- Precision: 100.00%
- Citation Accuracy: 100.00%
- Sources: github

GitHub practitioner repos match inference/GPU/deployment keywords.

### FERC transmission planning requirements

- Buckets: `regulatory`
- Results: 0
- Precision: 0.00%
- Citation Accuracy: 0.00%
- Sources: none

**Gap:** No FERC documents ingested yet. Run `make ingest-ferc MAX_DOCS=500` to populate the regulatory bucket.

### MLOps pipeline for energy sector

- Buckets: `practitioner`, `research`
- Results: 10
- Precision: 100.00%
- Citation Accuracy: 100.00%
- Sources: github, arxiv

Cross-bucket query successfully retrieves from both ingested sources.

### renewable energy integration regulatory compliance

- Buckets: `regulatory`, `research`
- Results: 10
- Precision: 100.00%
- Citation Accuracy: 100.00%
- Sources: arxiv

Research hits present; regulatory bucket still empty (FERC not ingested). Citation accuracy reflects ArXiv-only hits against an eval case that also expects FERC.

## Interpretation

- **Retrieval works** when the corpus contains documents in the expected bucket and source.
- **Regulatory vertical is the main gap** — zero FERC docs means regulatory eval queries and agent briefs cannot cite primary regulatory sources until ingestion completes.
- **OSTI not tested in eval** — API unreachable from some networks; would add DOE/NREL reports to the `research` bucket.
- **Scale matters** — 77 documents is sufficient to demonstrate the pipeline but not to reach production coverage or the 50k assessment target. Keyword-based eval precision is optimistic at this scale because the candidate pool is small.
- **Recommended before submission review:** `make ingest-ferc MAX_DOCS=200`, expand ArXiv backfill, re-run `make reindex && make evaluate`.

## How to regenerate

```bash
make evaluate
```

Writes this file and `data/evaluation_results.json`.
