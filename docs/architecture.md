# Architecture and security principles

Phase 0 provides API composition, validated settings, logging, and tests.
Phase 1 adds local dataset ingestion without profiling or cleaning.
Phase 2 adds a read-only profiling package and service over that ingestion interface.
Phase 3 interprets the existing profile through a separate read-only quality engine.
Phase 4 applies explicit cleaning plans to separate working DataFrames.
Phase 5 builds conservative cleaning decisions from profile and quality evidence.
Phase 6 computes structured EDA on an explicitly supplied or original DataFrame.
Phase 7 consumes EDA and that same DataFrame to select bounded Plotly specifications.
Phase 8 translates existing analytical evidence into validated descriptive insights.
Phase 9 composes these artifacts into a versioned, structured analytical report.
Phase 10 presents those artifacts through a responsive Next.js frontend.
Phase 11 saves and renders dashboard presentation configurations over existing chart IDs.
Phase 12 exports saved dashboards and existing chart artifacts as static PDFs.
Phase 13 maps supported questions to validated analytical intents and evidence-backed answers.
The API layer is `backend/app/api`; shared infrastructure is `backend/app/core`.
`main.py` only composes the application. The application factory accepts settings
and creates an independent registry and service for each application instance.

Dependency direction:

```text
Frontend -> FastAPI API -> Application / orchestration -> Domain / data processing
```

Future modules will cover evaluation. Route handlers
must remain thin and delegate business logic to the application layer.

## Project-wide principles

1. Never commit secrets; use local environment configuration.
2. Never expose environment credentials in API responses.
3. Never log secrets, credentials, uploaded contents, or user datasets.
4. Preserve original uploaded datasets separately from processed datasets.
5. Make future processing deterministic and reproducible wherever possible.
6. Make cleaning operations explainable and auditable, recording transformations.
7. Never send arbitrary sensitive data to LLMs without an explicit controlled design.
8. Never let LLMs execute arbitrary Python or manipulate datasets outside controlled interfaces.
9. Keep API endpoints thin, with application and processing responsibilities separate.
10. Keep these boundaries compatible with future security controls without building them early.

## Current behavior

Settings validate at startup. Invalid settings fail startup rather than silently
falling back. Environment variables override the root `.env`, which overrides
defaults. The health response contains only process health, never settings.
FastAPI's built-in request-validation handling remains in place. A single
`IngestionError` carries a safe error code, message, and HTTP status; the API
adapter serializes it consistently. Expected parser errors are mapped at loader
boundaries, and storage failures are logged with fixed messages, never raw
exception text, contents, or paths. There is no blanket exception handler.

Logging uses the standard library at INFO level and respects existing host logging
configuration. Debug defaults to false; enabling it is for local development only.
Keep `DEBUG=false` outside local development; framework debug tracebacks must not
be exposed to untrusted clients.

## Ingestion boundaries

```text
api/datasets.py -> DatasetService -> loaders + DatasetRegistry
                       |
                       +-> UUID-based local original storage
```

- `models.py`: immutable public metadata and internal metadata with a storage path.
  API response models omit the internal path even when given the internal model.
- `validators.py`: filename suffix and structural header checks without normalization.
- `loaders.py`: UTF-8 CSV records and openpyxl worksheet values become pandas
  object-dtype DataFrames. Reading raw headers avoids pandas' duplicate-header
  renaming and default type/NA inference. Excel formulas remain expressions.
- `registry.py`: a small protocol exposing register/get/list/delete and a locked
  in-memory implementation. It holds metadata only, not file bytes or DataFrames.
- `service.py`: bounded copies, limit checks, original preservation, registration,
  reload, and deletion. Its lock prevents reload/delete races within the process.
- `api/datasets.py`: synchronous thin handlers run blocking work in FastAPI's
  thread pool. Upload streams are closed after service calls. Application state
  provides the shared service through a typed dependency.

Phase 1 uses local filesystem storage and an in-memory dataset registry.
Persistence will be introduced in a later phase. The registry is development-only,
non-persistent, and process-local. Use one worker. Restarting does not recover
registrations from disk, and no orphan-scanning behavior is implemented.

## Deterministic source interpretation

CSV's first record contains exact text headers; values remain strings. Blank
records remain empty-value rows; nonblank ragged records fail validation. UTF-8
BOM is recognized without altering original bytes. Excel chooses the first sheet
with any non-empty cell in workbook order, then validates its first row as headers.
That sheet must contain at least one data row; invalid or header-only first
non-empty sheets do not trigger fallback. Blank/duplicate/non-text headers fail.
Headers-only datasets are rejected for both formats. No values are filled,
deduplicated, normalized, or filtered. openpyxl decodes Excel's native cell types;
the stored cell rectangle determines the DataFrame dimensions.

## Storage lifecycle and safety

`DATA_DIR` resolves against the repository root when relative. Uploads go to
`uploads/{uuid}/original{controlled_extension}`. Names supplied by clients are
metadata only. Registry metadata includes UTC timestamps and selected-sheet names.
Only `.csv` and `.xlsx` are supported; `.xls` is rejected, including at settings
validation. Content must also pass the selected parser.

Uploads are copied in at most 64 KiB chunks, reading at most one byte beyond the
configured maximum before rejecting. No parsing starts before that check completes.
The file is created exclusively; unsuccessful ingestion removes its own file and
empty directory. Cleanup failures are logged without masking the original error.

Deletion requires a registered UUID and a path matching the generated path. The
service checks resolved paths, symlinks, and Windows junctions. It unlinks only
that original and removes the empty UUID directory, never recursively deleting.
The registration is removed after file operations succeed. If removing a nonempty
directory fails, metadata remains for retry even though the original may already
have been deleted. Missing originals are tolerated during deletion, but reload
returns a storage error. No crash-atomic filesystem/registry transaction is claimed.

The trusted local storage directory must be writable only by the application user.
Resolved-path checks do not provide race-free security against another local
process changing paths mid-operation. Multipart spooling, Excel decompression,
and DataFrame memory are not bounded by the source-file byte limit. See the README
for format and resource limitations. These boundaries allow future persistence
and background orchestration without exposing loader/storage details to Phase 2.

## Profiling boundaries

```text
GET /datasets/{id}/profile
  -> ProfilingService.profile(id)
      -> DatasetService.get(id) / load_dataframe(id)
      -> DatasetProfiler.profile(dataframe, dataset_id=id)
          -> deterministic type inference and column statistics
          -> typed DatasetProfile
```

The API has no file access, statistical calculations, or loader duplication. The
profiling service retrieves existing metadata and loads through ingestion. The
standalone profiler knows neither HTTP nor storage and can be tested with ordinary
DataFrames. Models reject non-finite JSON numbers. `ProfileInputError` handles
unsupported input structures with a safe 422 response; existing ingestion errors
preserve missing-dataset and storage-error behavior.

Profiling is read-only. It does not assign to columns or source arrays, change
dtypes, rewrite original files, store derived datasets, or update registry entries.
Per-column temporary Series/lists support exact counts and numerical calculations;
there is no full-frame copy. In particular, numeric strings stay strings, while
native numbers in object columns can be summarized without modifying their dtype.
Temporary numeric scaling improves moment calculations at extreme magnitudes; it
is an internal arithmetic step, not a persisted dataset transformation.

Thresholds live in the validated `ProfileOptions` model, not scattered literals.
`PROFILE_TOP_N` configures API frequency limits; standalone callers can supply
other options. Responses include these options and the rule version. No random
sampling, wall-clock timestamps, profile cache, or external inference services are
used. Exact calculations are repeated per request using the locked dependency stack.

Datetime candidates are distinguished from actual datetime values. Mixed scalar
types conservatively remain unknown. Category summaries are bounded; free-text
columns expose lengths only. The full conventions and limitations are documented
in [profiling.md](profiling.md). **Phase 2 does NOT clean or modify datasets** and
does not calculate an overall quality score or generate insights/charts.

## Quality assessment boundaries

```text
GET /datasets/{id}/quality
  -> QualityService.assess(id)
      -> ProfilingService.profile(id)     # One call, one ingestion load
      -> QualityEngine.evaluate(profile)
          -> quality rules -> evidence -> dimension scores -> report
```

`quality/models.py` defines report, dimension, issue, recommendation, severity,
category, and status contracts. `rules.py` consumes only `DatasetProfile`, with
centralized severity thresholds and bounded top-category comparisons. `scoring.py`
contains the transparent component formula, weights, and status bands. `engine.py`
assembles a sorted deterministic report; `service.py` connects the existing profiler.
The quality package does not import pandas or access the filesystem. It creates
neither another dataset registry nor a second loading path.

The profiler's numeric summary adds an optional `outliers` block. It reuses already
computed Q1/Q3/IQR and applies one vectorized fence comparison to the existing
finite numeric array. There is no row-by-row quality scan or second DataFrame load.
Existing profile fields and CRUD behavior are retained; older profile objects
without this extension remain accepted with outlier health unassessed.

Quality evaluation does not mutate the profile, DataFrame, dataset metadata, or
stored original. Tests verify each boundary, one loader/profiler invocation, and
identical repeated JSON. Reports omit wall-clock timestamps and use percent-escaped
rule/column identifiers. Issues sort by severity, category, column, then ID.
Recommendations link to issue IDs and only describe investigation; they execute
no cleaning decisions or transformations.

The weighted score is an engineering screening heuristic. Missing evidence is
represented by null component scores with zero effective weight, and remaining
weights are renormalized. Reports retain configured weights and coverage indicators.
Schema uncertainty, identifiers, constants, and high cardinality do not automatically
lower scores. Partial top-N case/whitespace evidence and IQR extremes warrant
investigation rather than claims of invalid data. Quality responses do not echo
category labels, text samples, or storage paths. Existing service errors remain in
effect. See [quality.md](quality.md) for formulas, thresholds, and limitations.

Phase 3 remains read-only. Phase 4 implements controlled transformations;
Phase 5 implements deterministic cleaning decisions. Phase 6 adds analytical
computation. Phase 7 adds visualization specifications; Phase 8 consumes analytical evidence.

## Explicit cleaning boundary

`api/cleaning.py` validates a discriminated `CleaningPlan` and delegates to
`cleaning/service.py`. The service loads the original through `DatasetService`
once, then calls `CleaningPipeline`. No quality recommendation is executed.

```text
DatasetService.load_dataframe -> CleaningService -> CleaningPipeline
                                                     |
                                supplied operations, in supplied order
                                                     |
                              working copy -> operation -> validation -> audit
                                                     |
                                     CleaningOutput
                                       |         |
                         separate DataFrame     metadata/audit -> HTTP
```

The package separates Pydantic models, typed errors, operation execution,
postcondition validators, pipeline accounting, and the service adapter.
Each operation returns a fresh frame and validated audit. A failure discards the
working result; the error retains the failing operation ID and completed audit
prefix. No partial dataset is committed. Empty plans return an unchanged copy.

Original values, index, dtypes, metadata, and uploaded bytes remain intact.
Supported cells are scalar; nested mutable objects and invalid column headers
are rejected. No cleaned files or registry entries are created. Existing profile
and quality routes continue to assess the original. The API returns JSON-safe
metadata only; internal callers receive the separate cleaned DataFrame.

Validators check row/index and ordered column identity, untouched values/dtypes,
missingness changes, conversion dtypes, duplicate removal, infinity removal,
IQR fences, and final removal accounting. Explicit removal of every column is
allowed with a warning; unexpected removal of every existing row fails.
There is no arbitrary retention threshold.

See [cleaning.md](cleaning.md) for supported operations, deterministic policies,
audit semantics, examples, costs, and limits.

## Cleaning decision boundary

```text
GET /datasets/{id}/cleaning-plan
  -> CleaningDecisionService
    -> ProfilingService.profile(id)              # one load and one profile
    -> QualityService.assess_profile(profile)    # reuse, no load
    -> CleaningDecisionEngine.evaluate(profile, quality)
      -> versioned CleaningPlan: actions / review_items / abstentions
```

Detection (Phase 2), assessment (Phase 3), decisions (Phase 5), and execution
(Phase 4) remain separate. `decision/engine.py` and `decision/rules.py` consume
models only; they cannot access storage, reload data, or call the executor.
The new `QualityService.assess_profile` method delegates to the existing quality
engine. The old quality route keeps its existing behavior.

Two additive profile fields provide previously missing evidence:
`ColumnProfile.outer_whitespace_count` counts only strings changed by outer trim;
`CategoricalStatistics.mode_is_unique` records whether the exact full frequency
table has a unique maximum, even when top-N output hides ties. Existing profile
payloads lacking these fields remain readable and default to unknown evidence.
Mode evidence reuses the existing counts; whitespace adds one per-column pass
inside profiling. Decision generation itself never scans the DataFrame.

The decision plan and Phase 4 execution plan are different models in their own
packages. Proposed operation specifications are validated against Phase 4's
existing contract. Explicitly calling `decision_plan.to_execution_plan()` exports
only APPLY items, preserving their order, without executing them. REVIEW items
must be reconsidered and configured separately; ABSTAIN is never executable.
Neither the GET endpoint nor the existing POST clean endpoint changes this boundary.

Identifier/name/UUID protections override column cleaning. All-null and constant
schema reviews suppress conflicting column transformations. Infinity precedes
missingness, which precedes whitespace and outlier review. Deduplication precedes
other transformations and demotes automatic imputation because counts may change.
Plans use fixed priorities, stable SHA-256-based action IDs, finite scalar evidence,
source rule versions, and no timestamps/randomness. No raw category labels or
filesystem paths are copied into plans. See [decisions.md](decisions.md).

## EDA boundary

```text
GET /datasets/{id}/eda -> EDAService -> DatasetService.load_dataframe
                                          |
                                     source=original

CleaningService.clean -> CleaningOutput -> EDAService.analyze_cleaned
                                          |
                                     source=cleaned

Explicit DataFrame -> EDAService.analyze_frame -> source=supplied
                                          |
                                      EDAEngine
                                          |
                      profile exact input once using DatasetProfiler
                                          |
                reused statistics + extra quantiles/text metrics + Pearson
                                          |
                     finite JSON EDAReport and deterministic findings
```

The analysis package separates models/options, additional statistics,
distribution heuristics, bounded relationships, orchestration, and service
integration. Phase 4 and Phase 5 behavior is unchanged. The GET route has no
cleaned-output registry to read: it explicitly reports original data and never
executes cleaning. Internal callers pass the real cleaned DataFrame without
persistence or downloads. A fresh profile of that exact frame prevents accidental
reuse of original statistics after cleaning.

Original and cleaned frames are read-only. Temporary numeric arrays mask infinity
only for calculations. Identifier/name/UUID signals exclude analytical columns;
the profiler remains the sole semantic classifier. Correlation is capped at 100
columns with explicit exclusions and pair counts. No grouped Cartesian product,
visualization, LLM, or external service is used. See [eda.md](eda.md) for formulas,
thresholds, resource costs, source limitations, verification, and example reports.

## Visualization boundary

```text
GET /datasets/{id}/visualizations
  -> VisualizationService
    -> existing DatasetService.load_dataframe (once, source=original)
    -> EDAEngine.analyze (once, matching frame and configured category/pair limits)
    -> VisualizationEngine.generate(frame, eda)
      -> deterministic candidates and eligibility
      -> family/total limits before rendering
      -> bounded chart data -> Plotly validation -> plain JSON report

CleaningOutput + matching cleaned EDA -> VisualizationService.generate_cleaned
Explicit DataFrame + optional matching EDA -> VisualizationService.generate_frame
```

No cleaned dataset registry, storage, frontend, or implicit cleaning is introduced.
The original GET fallback is explicit in `source`; callers wanting cleaned charts
pass the actual Phase 4 output. Supplied EDA is reused, avoiding a second profile
or correlation pass. The service checks dataset/source compatibility for cleaned
input, and the engine checks shape/header compatibility. Same-shape stale reports
cannot be detected without a data fingerprint: internal callers must provide EDA
from the exact same immutable snapshot.

The visualization package separates typed models/options, EDA-based selection
rules, bounded chart rendering, Plotly/JSON serialization, errors, and orchestration.
It uses no independent semantic inference or pairwise correlation calculation.
Identifier protections include the EDA exclusion reasons carrying profiler name
and UUID signals. Unknown/text/date-candidate fields get no direct charts.

Histograms aggregate all finite values into bounded bins; boxes reuse quartiles
and finite range. Categories and missingness reuse EDA counts. Scatter and line
charts expose only selected numeric/date coordinates, with disclosed deterministic
positional selection above limits. Category axes use ordinal keys so truncated
labels cannot merge distinct bars. Display labels are HTML-escaped. Metadata
column names retain identity and must be rendered as text by future clients.

Environment-backed configuration has finite upper bounds and cross-field
validation. Omission details are capped while total omission counts remain exact
for considered candidates. Safe typed errors map to 422 without library messages;
existing dataset lookup errors retain 404. Plotly is the only new direct dependency.
See [visualizations.md](visualizations.md) for rules, defaults, performance checks,
Plotly conventions, and the Phase 8 boundary.

## Phase 8: evidence-grounded insights

Phase 6 supplies analytical evidence, Phase 7 supplies visualization, and Phase 8
supplies bounded interpretations of existing evidence. `insights/evidence.py`
extracts aggregate facts from typed EDA, profile, and quality reports. `rules.py`
creates stable identities and deterministic language. `generator.py` selects by
documented severity/type/column ordering and caps each family and the total.
`validator.py` verifies finite models, column existence, exact evidence identity,
and approved wording. `narrative.py` optionally overlays provider-selected text
only after batch and per-insight validation. No LLM-generated code is executed.

`EDAEngine.analyze_with_profile` exposes the profile already computed by Phase 6;
the existing `analyze` contract is unchanged. The insight service loads once and
profiles once, then passes that profile to the existing QualityEngine. The HTTP
service uses `PROFILE_TOP_N` so quality evidence respects the same bounded
category inspection as the existing quality endpoint. No duplicate correlation
or independent quality scoring implementation is introduced.

Internal `generate_reports` accepts an existing report snapshot without scanning
data. `generate_cleaned` accepts the explicit transient cleaning output. Reports
must belong to the same immutable snapshot; identity, source (for charts), shape,
schema and profile-version checks reject incompatible reports. As with Phase 7,
same-shape stale reports require caller discipline: no data fingerprint exists.

The HTTP endpoint analyzes stored originals using existing dataset lookup/404
behavior; no new ownership/authentication system is introduced. Chart IDs are
attached only when an actual matching VisualizationReport is supplied internally.
Charts are not persisted, cached or regenerated by Phase 8, so HTTP insights have
empty chart references. Original files, cleaned frames, plans, audits, profile,
quality, EDA and visualization reports remain unchanged.

The optional async provider receives one byte-bounded batch of aggregates, opaque
insight IDs and anonymized column references. It never receives raw records,
category labels, text samples, filenames, storage paths, environment variables or
credentials. Provider output is untrusted: a closed vocabulary of approved
evidence-backed sentences prevents invented claims, including paraphrased causal
or predictive claims that a blacklist could miss. This deliberately limits prose
flexibility. Failed, oversized or unavailable narratives return safe warning codes
and the original deterministic insights. No external provider or SDK is bundled.

See [insights.md](insights.md) for thresholds, configuration, examples and limits.

## Phase 9: structured report composition

Phase 8 owns evidence-backed insights; Phase 9 owns structured report composition.
`ReportComposer` accepts typed Phase 2–8 artifacts and projects a bounded dataset
schema, preserves the analytical sections, adds factual counts, and aggregates
typed warnings and known limitations. It accepts no DataFrame and calls no
analytical engine, cleaner, visualization generator or narrative provider. Source
artifacts are defensively copied so nested dictionaries cannot alias the inputs.

`ReportService` is the lazy orchestration adapter for the existing application,
which has no persisted upstream-artifact store. It loads once, profiles/analyses
once, and invokes each existing downstream engine once. Its shared EDA category
limit is the maximum of 10, PROFILE_TOP_N, and the visualization top-N setting.
The existing profile summary is sliced to PROFILE_TOP_N for Phase 3/5 rules;
this preserves the quality endpoint's bounded category inspection without a
second scan. Visualization selection and rendering remain in Phase 7. Insight
generation, including any configured optional provider, remains in Phase 8.
Composition itself never regenerates charts or narratives. No report database,
cache, background job, persistence or new dependencies are introduced.

`GET /datasets/{dataset_id}/report` analyzes stored originals with the existing
lookup/404 behavior. Past HTTP cleaning output is not retained, so report cleaning
execution is `not_available`, with reason `execution_artifact_not_supplied`.
This is not evidence that cleaning never occurred. Internal callers can supply
the execution audit explicitly and identify whether the analytical snapshot is
original, supplied or cleaned. Proposed actions remain distinct from execution;
review items and abstentions retain their Phase 5 grouping.

The report schema version is fixed at `1.0`. A SHA-256 content identity includes
sections, evidence, configuration, versions, warnings and limitations; it excludes
the UTC generation timestamp and the identity field itself. Validation checks
dataset identity, applicable shapes/sources, unique IDs, counts, chart references,
cleaning audit continuity, bounded warnings, metadata consistency and finite JSON.
Configuration uses domain-option allow-lists rather than application settings.
Typed errors return safe 422 responses without underlying exceptions.

There are no dataset records, text samples, storage paths or credentials added to
reports. Existing bounded categorical summaries and Phase 7 chart coordinates are
preserved; no chart payload is duplicated. Reports provide a future rendering
contract for the Phase 10 frontend and future PDF generation. Phase 11 dashboards
reference Phase 7 charts directly rather than persisting copies of report charts.
See [reports.md](reports.md) for the exact sections, API and limitations.

## Phase 10: frontend presentation

The Next.js App Router application in `frontend/` consumes the existing FastAPI
routes. React components display typed artifacts; no statistical, cleaning,
profiling, scoring, chart selection or insight-generation logic moves into the
browser. Backend analytical services and endpoint behavior remain unchanged.

The application shell owns navigation; a dataset layout shares metadata across
overview, profile, quality, cleaning, EDA, visualizations, insights and report.
Reusable analytical views also render the complete report's ten sections.
Upload and library screens provide CSV/XLSX transfer progress, safe errors,
metadata search, and explicitly confirmed deletion.

`lib/api.ts` is the request boundary. Types are generated from the exported backend
OpenAPI contract, and AJV validates responses at runtime. Public browser API
configuration is separate from the fixed server proxy destination. No backend
secrets are exposed. Backend text is rendered without HTML injection, dataset IDs
are validated, and user filenames do not become paths.

SWR stores artifacts in memory with request deduplication, focus/reconnection/mount
revalidation, explicit refresh and mutation invalidation. Overview and report share
a cache key; unrelated pages do not fetch the full report. The backend remains
synchronous and lazy. UI loading states describe pending requests without claiming
unobserved pipeline stages or completed cleaning. A supplied execution audit is
rendered separately from recommended actions.

Plotly is dynamically imported on the client near visible charts. The renderer
clones Phase 7 specifications, preserving analytical values and configuration,
then handles resizing and cleanup. Expansion changes only presentation. Chart
image export and cloud controls are disabled. Phase 12 separately adapts the same
chart artifacts for browser-free static PDF rendering.

Responsive navigation, contained table scrolling, labeled controls, visible focus,
textual severity and native confirmation dialogs support desktop/tablet/mobile
usage. Vitest covers contracts and components; Playwright covers live CSV/XLSX
workflows at three viewport sizes against an isolated backend and synthetic data.
See [frontend documentation](../frontend/README.md) for setup, routes, cache
behavior, test commands, security boundaries and known limitations.

Phase 10 introduced the frontend presentation layer without authentication,
analytical backend features, report downloads or dashboard storage.

## Phase 11: saved dashboard configuration

`backend/app/dashboard` adds bounded frozen models, a replaceable repository,
reference validation and orchestration. Dataset-scoped REST routes create/list/
get/update/delete configurations. The repository uses process-local locked storage,
matching the existing dataset registry. Atomic version comparisons reject stale
updates with 409. No database or analytical service changes are introduced.

The source of truth remains `VisualizationReport` and its existing `ChartSpec`
objects. A dashboard stores metadata and chart IDs with grid coordinates, never
chart payloads. Nonempty saves validate references using the existing visualization
service once. The renderer resolves IDs through the existing visualization API.
Strict schemas, bounded request bodies, overlap checks, and dataset-scoped lookups
prevent malformed configurations and cross-dataset access.

The frontend adds a list, local-draft builder and view mode. It reuses lazy Plotly
rendering, shared API communication, runtime contract validation and SWR caching.
Pointer/keyboard layout controls affect presentation only; explicit Save is the
sole persistence operation. Mobile/tablet layouts stack without overwriting desktop
geometry. Failed saves preserve drafts and conflicts allow explicit latest-version
recovery. Dashboard deletion removes configuration only.

See [dashboards.md](dashboards.md) for limits, routes, process lifetime, security,
test coverage and known limitations. Ask DataForge-AI is documented below.

## Phase 12: saved dashboard PDF export

The export service resolves a saved, dataset-scoped dashboard and validates its
referenced Phase 7 chart artifacts from a bounded process-local cache. It never
loads raw data or invokes analytical services. The visualization service retains
copies of completed original-dataset artifacts; unavailable copies return an
actionable error rather than regeneration during export.

A closed Matplotlib adapter draws supplied coordinates and summaries directly,
then composes vector A4 PDF pages with deterministic ordering, readable layout,
metadata and pagination. No production browser or temporary image files are used.
PDF generation is serialized per process and bounded by chart, page, byte and
cooperative time limits. The frontend downloads binary responses only from saved
view mode, verifies the saved version, and provides pending/error/retry states.
See [exports.md](exports.md) for the API, cache recovery, limits, security and checks.

## Phase 13: constrained analytical questions

`backend/app/ask` owns the closed DSL, whole-question parser, semantic validation,
explicit operation dispatch, bounded answers and optional provider boundaries.
`POST /datasets/{dataset_id}/ask` accepts only a question. Dataset resolution and
shape checks precede analysis. Request-local context loads the original once,
profiles once, and derives only the necessary existing quality/EDA/chart artifacts.
EDA can accept the already computed, scope-checked profile; uncached visualizations
retain Phase 7's own configuration through its profiled-original entry point.

Scalar/profile answers reuse authoritative statistics. Explicit group aggregation
and sum are bounded deterministic computations, not a general query engine. Every
successful answer carries source, dataset, column and operation provenance. No
arbitrary expressions, SQL, code, filters, raw-row responses or data mutation are
accepted. Existing reports, dashboards and exports keep their contracts.

Optional async providers follow Phase 8's timeout and approved-narrative pattern.
Parsing receives only question/schema/DSL context; narration selects approved
wording. No provider receives raw datasets or execution tools. Local parsing works
without any external model. Logs expose operation metadata, never questions or
provider payloads. The frontend adds a scoped single-question workspace with
structured answers, existing table/chart components, clarification and evidence.
See [ask.md](ask.md) for supported operations, privacy, limits and verification.
Phase 14 adds the offline evaluation layer described below.


## Phase 14: evaluation and benchmarking

`backend/app/evaluation` is a development-only caller of existing domain engines and
in-process HTTP adapters. Production request handling does not import evaluation.
Typed synthetic corpus literals and ground-truth manifests live in
`docs/evaluation/manifests`; Python/statistics oracles independently calculate
numeric expectations. The runner evaluates component contracts, constrained Ask
intent/results/abstention, scope and injection boundaries, canonical replay and an
optional three-size performance suite. Results have explicit failure classes and
produce JSON plus Markdown. Baseline creation is explicit and refuses overwrite.

No product algorithms or request schemas changed in this phase. The existing
Playwright suite remains the browser regression layer. See
[evaluation methodology](evaluation/methodology.md) and
[measured baseline report](evaluation/reports/v1.0.md).
Phase 15 Production Hardening is not implemented.

## Visualization intelligence enhancement (existing engine)

Visualization now builds a bounded metadata reservoir from profile-derived EDA
evidence, scores candidates by analytical intent, canonicalizes equivalent views,
and selects complementary intent coverage before rendering. ChartSpec adds
optional intent/selection fields while preserving old chart identities for
unchanged views. New pie/donut, area, and correlation-heatmap types use the same
artifact, frontend renderer, dashboard references, report composition, and Ask
lookup operation. The PDF exporter extends its closed trace vocabulary explicitly.

Strict numeric/ISO-text plotting projections are temporary and disclosed. They do
not change original profile/quality/cleaning semantics; bounded supplemental EDA
uses the existing statistical implementation. Native-data statistics and the
correlation matrix are reused. Selection remains deterministic and independent
of narrative providers. See [rules and complexity](visualization-intelligence.md)
and [evaluation 1.1](evaluation/reports/v1.1.md). This enhances the existing engine
and adds no roadmap phase.

## Cleaned dataset download enhancement (existing cleaning pipeline)

The Phase 4 explicit-plan API still returns transient output as described above.
A separate server-authoritative `CleanedExportService` now composes the existing
Phase 5 decision service, `to_execution_plan()` converter and Phase 4 cleaning
service. It publishes only APPLY results after postconditions and bounded CSV/XLSX
serialization. REVIEW/ABSTAIN never become operations in this path.

The ingestion storage service owns a locked derivative scope alongside each
immutable original. An atomic bundle contains both downloads and their execution
manifest; one current version is retained and dataset deletion removes it.
Source/plan/configuration hashes provide reuse and stale-result protection.
The Cleaning page reads this execution separately from analytical reports;
ordinary profiles, charts, reports and Ask still analyze originals. This does not
introduce a cleaned analytical dataset registry or change the transient internal
`generate_cleaned` interfaces. See [API, limits and lifecycle](cleaned-dataset-export.md).
