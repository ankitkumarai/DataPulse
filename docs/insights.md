# Phase 8: AI Insight Engine

`GET /datasets/{dataset_id}/insights` returns descriptive, evidence-grounded
insights. It works offline by default and never changes the uploaded data. UUID
validation and missing-dataset 404 behavior follow existing routes. CSV strings
retain their profiler interpretation; only native numeric/datetime values receive
those analyses unless a caller supplies an explicitly cleaned frame internally.

Phase 6 produces analytical evidence. Phase 7 produces chart specifications.
Phase 8 extracts facts, builds deterministic candidates, validates them, optionally
overlays a constrained narrative, and returns an InsightReport.

## Evidence and rules

| Type | Evidence and eligibility | Interpretation boundary |
| --- | --- | --- |
| Missingness | Existing count and percentage, at least 20%; important at 50%, otherwise warning | Cause is unknown |
| Distribution | EDA shape, skewness, finite count; unavailable shape omitted | Skewness cutoff defaults to 0.5; no normality/significance claim; insufficient data explicitly labeled |
| Outlier | Assessed IQR count greater than zero, percentage, fences, multiplier | Potential statistical outliers may be legitimate; no deletion or error/fraud claim |
| Correlation | Existing strong Pearson pairs, coefficient, absolute coefficient, pair count | Reuses EDA threshold (default 0.7); association only |
| Categorical | Top category share at least EDA threshold (default 80%), distinct/non-null counts | No category labels or business meaning |
| Temporal | Native datetime min/max, range in seconds, observed count; unavailable/uncertain ranges omitted | No trend, seasonality or forecast |
| Cardinality | Profiler unique counts/percentage and high-cardinality/potential-identifier flags | Definite identifier wording only for the profiler's identifier classification |
| Data quality | Existing assessed Phase 3 dimension score, status, issue count | No second score; unknown dimensions omitted |

Identifiers excluded by EDA do not acquire numeric or category analyses here.
Quality warning severity follows existing needs-attention/poor/critical statuses;
outliers are warnings, and other findings are informational. Severity controls
selection, not an overall dataset judgment. Sort order is important, warning,
info, then type, column tuple and quality dimension. Stable SHA-256 IDs incorporate
dataset ID, source, type, columns and dimension. A fact keeps its identity if its
metric changes; collisions from ambiguous concatenated column names are avoided.

Evidence extraction reads reports, never rows. The service profiles and analyzes
once, reuses that profile for quality assessment, and computes no independent
correlations. Internal `generate_reports(eda, profile, quality, charts=None)` skips
all dataset scans. Callers must supply the same immutable snapshot; matching
shape alone cannot establish freshness. Existing visualization IDs are attached
only to compatible chart types containing the insight columns. No charts are
regenerated or embedded. Since charts are not persisted, the HTTP route returns
empty `visualization_ids`; internal callers may pass a Phase 7 report.

Validation checks source schemas and compatibility, finite values, valid configured
thresholds, known columns, and exact equality with canonical evidence, including
type, severity, metric, values, source and chart links. Narratives must match an
approved choice for each field. Arbitrary causal, statistical, predictive or
business claims fail this closed-language validation. `evidence_strength` means
directly quoted existing metrics or a derived shape descriptor; it is not
statistical confidence or model confidence.

## Configuration and limits

All settings use the existing environment/.env infrastructure. No dependency was
added and no credentials are hardcoded.

| Environment variable | Default | Accepted bounds |
| --- | --- | --- |
| `INSIGHTS_MAX_TOTAL` | 30 | 0–100 |
| `INSIGHTS_MAX_MISSINGNESS` | 10 | 0–100 |
| `INSIGHTS_MAX_DISTRIBUTION` | 10 | 0–100 |
| `INSIGHTS_MAX_OUTLIER` | 10 | 0–100 |
| `INSIGHTS_MAX_CORRELATION` | 10 | 0–100 |
| `INSIGHTS_MAX_CATEGORICAL` | 10 | 0–100 |
| `INSIGHTS_MAX_TEMPORAL` | 10 | 0–100 |
| `INSIGHTS_MAX_QUALITY` | 10 | 0–100 |
| `INSIGHTS_MAX_CARDINALITY` | 10 | 0–100 |
| `INSIGHTS_LLM_ENABLED` | false | boolean |
| `INSIGHTS_LLM_MODEL` | empty | at most 200 characters; passed to injected provider |
| `INSIGHTS_LLM_TIMEOUT_SECONDS` | 30 | greater than 0, at most 120 |
| `INSIGHTS_LLM_MAX_EVIDENCE_ITEMS` | 30 | 0–100 |
| `INSIGHTS_LLM_MAX_OUTPUT_TOKENS` | 4096 | 128–16384 |

Zero limits disable that family or the whole output. Omission counts are exact
for eligible candidates, with at most eight per-type counters; they do not count
every unsupported statistical analysis. Generation metadata separately counts
insights whose LLM overlay was deferred. JSON never includes NaN or Infinity.

## Optional provider and privacy

The `InsightNarrativeProvider` protocol has one async `generate` method accepting
`prompt`, serialized aggregate `payload`, `model`, and `max_output_tokens`, and
returning a JSON string. Inject it into `InsightService` (or set its `provider`).
There is no bundled network adapter or default external model. Enabling LLM mode
without a provider produces deterministic results with `llm_unavailable`.

One batched call receives at most the configured item count and 131072 UTF-8 bytes.
It contains row/column counts, fixed aggregate evidence, hashed insight IDs,
anonymous `column_N` references, and approved narrative choices. No DataFrame,
record, category label, text sample, raw column name, filename, storage path,
environment variable, token or credential is included. Native date extrema are
included as aggregate coverage evidence. Prompt text separates FACT,
INTERPRETATION and UNKNOWN and explicitly prohibits unsupported claims, deletion
recommendations and code execution.

The structured response is `{"narratives": [{"insight_id": "...", "title": "...",
"summary": "...", "detailed_explanation": "..."}]}`. It must contain exactly the
requested IDs in order and only approved text choices. Evidence, columns,
severity and other fields cannot be overwritten. All items pass validation or
the entire batch falls back. This conservative first version lets the provider
select wording, not write unrestricted prose. It does not claim to validate
arbitrary natural-language factual entailment.

Providers must honor cancellation and the supplied token budget. The application
also bounds returned UTF-8 bytes to four times that token budget (16384 bytes by
default); this is an additional byte limit, not a provider-independent tokenizer.
Over-limit payloads/output, invalid schema/JSON, missing/duplicate/unknown IDs and
unsupported text yield `llm_validation_failed`. Timeout yields `llm_timeout`;
provider absence/errors yield `llm_unavailable`. Raw provider exceptions are
neither logged nor returned. Warnings are bounded and deterministic fallback
preserves all authoritative evidence. No retries or per-insight requests occur.

## API example

```sh
curl http://127.0.0.1:8000/datasets/DATASET_UUID/insights
```

The full generated [example report](insights-example.json) uses synthetic supplied
data and includes all eight types. Its structure is:

```text
dataset_id, source, row_count, column_count
insights[]:
  insight_id, insight_type, severity, title, summary, detailed_explanation
  columns, evidence, source, evidence_strength, warnings, visualization_ids
  llm_generated
summary, configuration, generation_metadata, warnings
generated_insight_count, omitted_insight_count, omitted_by_type
```

Internal `generate_cleaned(CleaningOutput, charts=...)` preserves the transient
cleaned frame and audit. HTTP continues to analyze the stored original; Phase 4
does not persist cleaned results. Future consumers must render column metadata
as text rather than HTML.

## Verification and deferred work

Tests cover each evidence family, thresholds, source mismatches, identifier
exclusion, cardinality, determinism, limits, finite serialization, immutable
snapshots, anonymous payloads, and mocked success/timeout/provider failure/
malformed JSON/schema/unsupported claims. API tests cover CSV/XLSX, empty internal
snapshots, unsuitable data, missing datasets and one-load/profile/EDA behavior.
Ingestion still rejects newly uploaded header-only files.

`uv run python -m scripts.verify_insights` starts a real temporary localhost server
and verifies CSV/XLSX upload → profile → quality → cleaning-plan → clean → EDA →
visualizations → insights, mock overlays/failures, deterministic repeats, finite
JSON and unchanged files/frames/reports/plans/audits. It removes its temporary data.

No report/PDF generation, frontend, dashboards, Ask DataForge-AI, autonomous cleaning,
grouped comparisons, significance/normality tests, causal inference, forecasting,
model training or unrestricted narrative generation is implemented.

Verified on 2026-09-17: `uv run pytest` passed 535 tests (0 failed, 0 skipped),
including all 458 pre-existing tests and 77 new tests. `uv run pytest --cov` also
passed 535 tests with 97% total branch-aware coverage. Ruff, formatting and mypy
checks passed. The real localhost CSV and XLSX lifecycle checks both passed.
Two existing Starlette dependency deprecation warnings remain.
