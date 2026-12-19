# Phase 9: structured analytical reports

Phase 8 produces evidence-backed insights. Phase 9 composes existing analytical
artifacts into a structured JSON report. It adds no statistics, cleaning rules,
chart-selection rules, independent LLM analysis, or full-report narrative model.

## API and fixed sections

```sh
curl http://127.0.0.1:8000/datasets/DATASET_UUID/report
```

`GET /datasets/{dataset_id}/report` returns schema version `1.0`:

```text
report_id, dataset_id, generated_at, report_version
dataset: dataset_id, source, dimensions, memory, duplicates, missingness counts
schema_profile: bounded column metadata, omitted_column_count, profile_rule_version
quality: existing DatasetQualityReport or null
cleaning: proposed_plan, proposed_plan_source, execution_status, execution_reason,
          execution_result, proposed_action_count, executed_action_count, cleaning_summary
eda: existing EDAReport or null
visualizations: existing VisualizationReport or null
insights: existing InsightReport or null
summary: deterministic factual counts/status
warnings: bounded typed warning objects
limitations: structured deferred-capability codes and descriptions
metadata: section_order, generated_from, availability, engine_versions,
          configuration, report_options, omitted_warning_count, timestamp_policy
```

The ten presentation sections always follow dataset overview, schema/profile,
quality, cleaning, EDA, visualizations, insights, summary, warnings, limitations.
The full [synthetic example](report-example.json) includes all analytical families.
It is a supplied snapshot, not an uploaded production dataset.

Quality preserves dimension scores, weights, normalization, issues and
recommendations. EDA preserves numeric/categorical/datetime/text summaries,
correlations, relationships, options, flags and limitations. Visualization counts,
omissions, configuration, chart IDs and Plotly specifications are unchanged.
Insights preserve IDs, evidence, warnings, chart references and optional narrative
metadata. Each full artifact is included once. The report adds no raw row samples.

Schema columns expose name, pandas dtype, semantic type, missing/unique counts
and percentages, constant status, potential-identifier status and high cardinality.
Dataset identity uses its UUID and explicit source; filenames and storage paths
are not copied from ingestion metadata.

## Cleaning and availability

`cleaning.proposed_plan.actions` are Phase 5 APPLY proposals, not executions.
`proposed_plan.review_items` and `proposed_plan.abstentions` retain their original
meaning. `execution_result.audit_log` holds supplied Phase 4 operations, counts,
changes, parameters, statuses, validation and warnings exactly as produced.

The current app does not persist cleaned frames or previous HTTP execution
results. The report route therefore returns `execution_status: "not_available"`,
`execution_reason: "execution_artifact_not_supplied"`, and a null execution result.
It never claims that APPLY actions ran, and never claims no prior execution
occurred. It does not execute an automatic cleaning plan.

Internal `ReportComposer.compose(profile, source=..., quality=..., plan=...,
execution=..., plan_source=..., eda=..., visualizations=..., insights=...)` accepts
already-produced artifacts. For cleaned evidence, the supplied execution's cleaned
dimensions must match; for original/supplied evidence, original dimensions match.
An original plan can accompany a cleaned snapshot with explicit `plan_source`.
`ReportService.generate_cleaned(output)` analyzes the explicit transient output,
preserves its audit, and produces proposals for that cleaned snapshot.

Only a profile is mandatory for pure composition. Missing optional sections are
null and explicitly `not_available` in metadata. Present artifacts with no
results are `empty`, not failed. Zero charts, zero insights, empty internal frames
and insufficient EDA remain valid. Dangling chart references are rejected even
when the chart section is absent. Upstream failures propagate through safe typed
errors; failed artifacts are never silently replaced with invented empty results.

## Reuse and performance

The composer has no filesystem, DataFrame, engine or provider access. It performs
schema projections, count checks, defensive copies of structured artifacts and
JSON hashing; it never copies a DataFrame or recomputes a statistic. Existing
artifact callers should use the composer to avoid all analytical work.

The API requires lazy generation because the app has no artifact cache. Its
service loads the dataset once, runs the existing profile/EDA pipeline once,
reuses that profile for quality and decisions, and calls the existing visualization
and insight engines once. No new analytical selection is implemented. A configured
Phase 8 provider may run once to produce the missing InsightReport; the composer
never calls it or regenerates an already-supplied narrative.

Shared EDA uses top-N equal to the maximum of 10, PROFILE_TOP_N and the configured
visualization top-N (all at most 20). Quality and decisions use a projection of
that existing category summary sliced to PROFILE_TOP_N, matching their normal
inspection limit without rescanning. The EDA snapshot's threshold (default 0.7)
defines available strong pairs; Phase 7 applies its existing configured filtering
to those pairs. Metadata captures the actual options. Default report artifacts
are tested against the standalone endpoints; custom shared options can legitimately
differ. Previously requested endpoint artifacts are not persisted or retrieved.

## Determinism and validation

The same artifacts and report options produce identical sections, references,
counts, warnings, ordering, summary, metadata and content identity. `report_id`
is SHA-256 over canonical sorted-key JSON excluding only `generated_at` and
`report_id`. `generated_at` is timezone-aware UTC. Use `content_json(report)` for
timestamp-independent equivalence. Different evidence or configuration changes
the ID; request IDs and wall-clock timing do not enter content identity.

Validation enforces fixed version/structure/order, dataset ID consistency,
applicable row/column/source consistency, unique chart/insight IDs, actual chart
references, counts and limits, cleaning audit continuity, quality dimension
structure, warning bounds, finite values and metadata configuration/version
consistency. No evidence is altered to make a mismatch pass. Same-shape stale
snapshots cannot be identified without an upstream data fingerprint; internal
callers remain responsible for supplying artifacts from the same snapshot.

All output is checked as JSON primitives. NaN, Infinity, unexpected Python objects
and prohibited sensitive-field keys fail safely. Datetimes in execution metadata
are serialized through existing domain contracts; the report timestamp uses
Pydantic's ISO representation. Plotly objects are never accepted: only Phase 7's
existing JSON specification is preserved. Safe report errors use HTTP 422 with
`report_validation_error` or `report_serialization_error`; existing missing-dataset
404 and invalid-UUID 422 behavior remains unchanged.

## Privacy, warnings and limits

Configuration snapshots explicitly include only profile options, EDA options,
visualization options and insight options. Engine versions come from artifacts.
Quality formulas and weights remain in the quality section. Application settings,
environment variables, secrets, credentials, storage paths and raw exceptions
are never added. Reserved sensitive-field keys in arbitrary nested artifact
dictionaries are rejected. User-provided metadata and existing bounded category
labels remain data, not instructions; render them as text in future clients.
The report is not a general-purpose PII redactor for upstream aggregate labels.

Raw text samples and complete files/records are excluded. Bounded category
frequencies, audit values and chart coordinates already exposed by the upstream
artifacts are preserved without extra raw-data extraction. Source artifacts are
deep-copied as structured models so editing a report's nested dictionary cannot
mutate its inputs.

| Report setting | Default | Bounds |
| --- | --- | --- |
| `REPORT_MAX_SCHEMA_COLUMNS` | 100 | 0–1000 |
| `REPORT_MAX_WARNINGS` | 100 | 0–1000 |

Zero disables the relevant displayed collection, with exact omission counts.
Existing EDA, visualization and insight limits remain authoritative. Warning
messages are capped at 500 characters, deduplicated by category/source/code/text,
and sorted deterministically. Sources include quality issues, execution validation,
EDA omissions/uncertainty, chart warnings/omissions, insight caveats/provider failures,
and missing sections. There is no ingestion warning artifact to invent.
Upstream warnings remain intact inside their original sections; the top-level
warning index is bounded. Schema truncation does not truncate analytical evidence.

The limitations collection is fixed at six actual deferred capabilities: causal
inference, forecasting, significance/normality testing, seasonality analysis,
grouped numeric relationships and raw-text NLP. No separate limitation configuration
or configurable schema version is needed.

## Verification and deferred work

Tests cover exact artifact preservation, pure composition without engine calls,
single lazy engine passes, original and cleaned audit states, missing/empty sections,
counts, chart links, duplicate IDs, tampering, finite serialization, safe errors,
configuration allow-listing, deterministic content and mutation isolation.

`uv run python -m scripts.verify_reports` starts a temporary real localhost server
and verifies CSV and XLSX upload → profile → quality → cleaning-plan → clean → EDA
→ visualizations → insights → report. It compares artifact sections, repeated
content, file bytes, frames, metadata, plans and audits, then removes temporary data.

The JSON schema is suitable for future frontend/dashboard/PDF consumers. No PDF,
DOCX, frontend page, dashboard, export, email, scheduling, sharing, report database,
full-report LLM generation, Ask DataForge-AI, forecasting or causal inference is implemented.

Verified on 2026-09-17: both `uv run pytest` and `uv run pytest --cov` passed
595 tests (0 failed, 0 skipped), including all 535 Phase 0–8 tests and 60 new
Phase 9 tests. Total branch-aware coverage is 97%. Ruff passed, formatting checked
113 files, and mypy passed across 99 backend files. Real localhost CSV and XLSX
workflows passed determinism, artifact equality, JSON safety and read-only checks.
Two existing Starlette dependency deprecation warnings remain.
