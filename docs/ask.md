# Phase 13: Ask DataForge-AI

Ask DataForge-AI is a constrained, read-only natural-language interface for the
selected dataset's stored original. It returns typed scalar, table, summary and
chart answers with evidence. It does not edit data or dashboard/report
configuration. The feature works without an LLM or external service.

**LLM = intent/narrative layer. Executor = numerical source of truth.**

## Architecture

Question → bounded API → whole-question local grammar or optional intent provider
→ closed Pydantic DSL → Phase 2 semantic validation → deterministic executor
→ structured result and provenance → optional approved narration → frontend.

`backend/app/ask` separates models, parsing, schema validation, execution,
orchestration, safe errors and optional provider boundaries. No new runtime or
frontend dependencies were added. The existing profile, quality, EDA and
visualization packages remain authoritative. Ask also performs bounded row extrema,
inclusive range counts, and explicitly requested chart construction.

Every request has a lazy context. It reads dataset metadata first, checks shape
limits, loads the DataFrame at most once, and profiles once when needed. EDA can
reuse that validated profile through an additive internal argument. Quality uses
the same profile. Existing cached Phase 7 artifacts are reused; absent charts are
generated only through the existing VisualizationService with the already loaded
frame/profile and its own configured EDA thresholds. Other artifacts have no
existing persistent cache, so they are
computed lazily per request rather than introducing a persistence redesign.
Blocked and clarification questions recognized locally do not load raw data. Questions
that may contain category values load the selected dataset once so those values can be
resolved locally before deterministic execution.

## DSL and examples

All models reject extra fields. Intents cannot contain dataset IDs, file paths,
expressions, code, arbitrary aggregation names or filters. The HTTP API accepts
questions only; intents are produced internally and always validated again.

| Operation | Local example | Result/source |
| --- | --- | --- |
| `dataset_summary` | Summarize the dataset | Counts from profile |
| `row_count` | How many records are in this dataset? | Exact stored row count |
| `column_summary` | Describe revenue | Column profile |
| `missingness` | Which columns have the most missing values? | Ranked profile table |
| `unique_count` | How many unique values in region? | Non-null cardinality |
| `duplicate_count` | How many duplicate rows are there? | Exact profile duplicate count |
| `aggregate` | What is the average revenue? | Profile statistic or bounded sum |
| `group_aggregate` | What is the average revenue by region? | Bounded computation table |
| `top_categories` | Show top categories in region | Profile frequencies |
| `distribution` | Show the distribution of revenue | Existing histogram |
| `correlation` | Show the correlation between revenue and profit | Existing EDA Pearson result |
| `correlation` | Show the strongest correlations | Existing strong pairs, sorted by absolute r |
| `outlier_summary` | Show outliers in revenue | Existing IQR summary |
| `quality_summary` | What data quality issues should I investigate? | Existing quality rules |
| `eda_summary` | EDA summary | Existing EDA findings |
| `visualization_lookup` | Plot revenue against profit | Existing scatter specification |
| `visualization_lookup` | Show revenue over time | Existing line specification |
| `row_extremum` | Which employee has the highest salary? | Matching row and exact value |
| `range_count` | How many employees are there in the age of 20-30? | Inclusive numeric count |
| `distinct_values` | What are the different education levels? | Bounded source-order values |
| `filtered_count` | How many customers with PG education purchased? | Equality-filtered row count |
| `filtered_aggregate` | What is the average age of UG customers? | Filtered numeric aggregate |
| `value_counts` | How many customers are there for each review type? | Counts and percentages |
| `group_rank` | Which education group has the most purchases? | Ranked filtered groups |
| `filtered_percentage` | What percentage did not purchase? | Matching rows / all rows |
| `create_chart` | Create a bar chart of salary by department | New bounded chart specification |

Supported aggregations are `count`, `sum`, `mean`, `median`, `min`, `max`.
Local synonyms include average, total, minimum and maximum. For grouping,
`Which region have the highest average revenue?` selects descending results;
`lowest` selects ascending results. Column names match selected schema names
case-insensitively. Normalized separators, simple plurals, and a single clear close
spelling such as "salery" can be resolved. Quote names with spaces using quotes or
backticks. Ambiguous names require clarification rather than an arbitrary selection.
Metric phrases may include a recognized dataset entity, so "average age of customers,"
"average customer age," and "average age in this dataset" resolve to the `Age`
column. The entity is inferred from identifier/name columns and the uploaded filename.
It is never used to bypass an unknown column.

Natural row-count forms include "how many customers are in the dataset," "total
number of customers," "customer count," and generic row/record wording. When one
unambiguous matching entity identifier such as `CustomerID` exists, the answer uses
its unique non-null count. Otherwise it reports the dataset row count. This avoids
counting repeated customer transaction rows as separate customers when the schema
provides a clear identity column.
The local grammar is deliberately limited English, not a general language model.
Equality filters resolve category values case-insensitively from bounded local dataset
values. Up to five conditions are combined with AND. This supports column-adjacent
phrases such as "PG education," values that uniquely identify a column such as "Male,"
boolean wording such as "purchased" / "did not purchase," and explicit `where`
phrasing. Category values never leave the local deterministic executor.

Example internal intent:

```json
{
  "operation": "group_aggregate",
  "group_by": "region",
  "measure": "revenue",
  "aggregation": "mean",
  "order": "group",
  "limit": 10
}
```

Numeric arithmetic/correlation requires eligible numeric semantic columns.
Identifiers and identifier signals are protected. Eligible numeric-looking CSV
strings are converted in memory only for the requested read-only computation;
the stored original and its ingestion semantics are unchanged.
Grouping/frequencies require categorical or boolean columns, excluding free text
and identifiers. Unknown columns fail validation. Count is allowed on any known
column because it only counts non-null observations, including identifiers.

## Numerical conventions and evidence

- Existing numeric profile statistics are reused, including finite-observation
  handling and scaled calculations. Sources are never rounded before computation.
  Sum uses scaled `math.fsum`; unrepresentable results serialize as null. Empty
  finite numeric groups return null instead of an invented zero.
- Count uses non-null values. Other numeric aggregations exclude null/nonfinite
  measures. Null group keys are excluded. Group labels are literal data; labels
  over 128 characters or ambiguous display collisions are rejected.
- Group output sorts by label by default, or value for highest/lowest requests;
  ties sort by label and unavailable values sort last. Group count is checked
  before aggregation and again during enumeration. Output truncation is disclosed.
- Top categories reuse at most 20 materialized profile entries; longer requested
  lists do not invent missing entries. Source label truncation is disclosed.
- Duplicate count uses `keep=first`. Unique count excludes nulls. Pearson uses
  existing pairwise finite observations, minimum-pair and zero-variance rules.
  The strongest-correlations answer lists only existing threshold-qualified pairs.
- Range counts include both endpoints. Highest/lowest row answers return every tie
  within the result limit and use a matching name or identifier column when one
  can be resolved.
- Filtered counts require every equality condition to match. Filtered averages use
  finite values after filtering. Value counts use non-null values. Percentages use
  all source rows as the denominator and report both the matching count and total.
  Ranked groups count matching rows and disclose ties in the returned table.
- Requested histograms and box plots use one numeric column; scatter plots use two
  numeric columns. Bar charts count one categorical column or show the mean of a
  numeric measure by category. Line and area charts keep source row order. Pie and
  donut charts are limited to eligible categorical columns.
- Frontend presentation uses the existing formatter, up to six decimal places.
  JSON retains backend calculation precision. Display rounding is separate from
  calculation. Null is displayed as “Not available”, never zero.

Every successful result includes evidence with dataset ID, referenced columns,
operation, source, artifact version, computation description and valid observation
count where available. Existing charts preserve Phase 7 metadata; requested charts
include bounded sampling metadata and a Plotly-compatible specification. Evidence links point to existing
dataset sections; grouped computations link to schema context, not a fabricated
stored query artifact. No filesystem path is used as a citation.

The same dataset and validated intent produce equivalent structured numerical
results and ordering. Provider choice may affect parsed intent or optional approved
wording; it never changes executor-produced values.

## Optional language providers and privacy

`IntentProvider.parse_intent()` and `NarrativeProvider.narrate_result()` are separate
async Protocols. Inject them into `AskService`; no vendor SDK, credentials, outbound
connection, or concrete external provider is bundled. `ASK_LLM_ENABLED=true` alone
does not install a provider. The design follows Phase 8's cancellable timeout,
bounded JSON output, safe fallback and approved-wording approach without changing
Phase 8 behavior.

Local parsing runs first and handles obvious questions even when a provider is
unavailable. Explicitly blocked and locally ambiguous questions never go to the
provider. For other questions an enabled provider receives only the question,
bounded column names/semantic types, and the DSL schema, as an untrusted JSON
payload separate from the fixed instruction prompt. It receives no DataFrame,
uploaded file, category values, row text, paths, credentials, settings or history.
User questions themselves can contain sensitive information: enabling an external
provider means opting to send that question and bounded schema to it.

Parser output must be bounded JSON that passes the DSL, column/type and resource
checks. Malformed or unsafe output is rejected without repair; local support
remains available and other requests receive safe unsupported responses. Timeout,
rate-limit and provider failures never expose raw diagnostics or fabricate values.

Optional narration receives only the validated operation, evidence-source names
and approved descriptive summary choices. It receives no raw group labels, chart
points, question, row text or full result. It can select approved wording only,
as in Phase 8; free-form claims, altered numbers, causality and invented trends
are suppressed. Narrative failure leaves the structured executor answer intact.

Prompt-injection defense is structural: user/schema text is untrusted payload,
never privileged instructions; the provider has no execution tools; every output
is parsed into an allowlisted DSL and resolved against the selected dataset.
The local blocked-language check is an additional conservative guard, not a claim
that keyword filtering alone solves prompt injection. Some unusual column names
containing blocked terms will not be accepted by the local grammar.

## API and frontend

`POST /datasets/{dataset_id}/ask`

```json
{"question": "What is the average revenue by region?"}
```

HTTP 200 carries typed `success`, `clarification`, `unsupported` or `error` status.
The body includes question, intent when successful, answer type, summary, scalar
values/table/chart, evidence, warnings and execution metadata. Missing datasets
return the existing generic 404; malformed input returns 422; request bodies over
8 KiB return 413. Successful route responses use `Cache-Control: no-store`.
See [the complete synthetic grouped-answer response](ask-example.json).

The dataset navigation now includes **Ask DataForge-AI**. Its accessible form has a
1,000-character limit, supported example questions, pending state, duplicate-submit
protection, errors/retry, and one current answer. Tables and charts reuse existing
components. Evidence is visually separate. Clarification options populate the
input without automatically submitting a guess. Navigation cancels the browser
request; switching datasets remounts the workspace. No persistent history or
implicit follow-up context is stored/sent. Backend thread work already running may
finish after browser cancellation.

## Limits and observability

These are per-request ceilings, configurable downward where ranges allow:

| Setting | Default / maximum |
| --- | --- |
| `ASK_MAX_QUESTION_LENGTH` | 1,000 characters |
| `ASK_MAX_ROWS` | 100,000 input rows |
| `ASK_MAX_COLUMNS` | 100 input columns |
| `ASK_MAX_CELLS` | 2,000,000 input cells |
| `ASK_MAX_GROUPS` | 50 (configurable up to 200) |
| `ASK_MAX_RESULT_ROWS` | 50 (intent default 10) |
| `ASK_MAX_RESULT_BYTES` | 1 MiB serialized answer |
| `ASK_LLM_TIMEOUT_SECONDS` | 10 seconds (maximum 30) per provider call |
| `ASK_LLM_MAX_OUTPUT_TOKENS` | 1,024 (maximum 4,096) |

Column names are limited to 128 characters, tables to eight columns, provider
parse context to 64 KiB, parser output to the smaller of 16 KiB and four bytes per
configured output token, and narrative output to 8 KiB. Chart rendering retains
existing Phase 7 limits and the final result byte ceiling. Browser response reads
are bounded to 1 MiB and timed out after 90 seconds. Provider implementations must
honor cancellation and token limits; this is not a distributed job system.

Shape limits bound profiling/computation work before file loading, group limits
prevent excessive enumeration, and row/byte limits bound answers and provider
context. Analytical work runs through the existing thread pool; no raw frames or
question/result caches are retained by Ask. There is no added global rate limiter
or hard interruption of in-process pandas calls in this phase.

Logs contain dataset ID, operation, duration, serialized result size, provider
status and answer status. No raw questions, dataset values, prompts or provider
exceptions are logged. Existing request-ID infrastructure is not present, so no
new request-ID subsystem is introduced. Dataset scope preserves current UUID
isolation; this does not introduce user authentication or permissions.

## Unsupported requests and phase boundary

Raw filter expressions, inequalities outside the bounded range operation, OR/NOT
expressions, std, arbitrary SQL/Python/JavaScript/shell,
filesystem/network queries, joins, mutations, forecasts, significance tests and
causal explanations are unsupported. Free-form “what changed” and underspecified
chart/group requests are not guessed. Equality filters and inclusive numeric ranges
are supported through the closed DSL. `Show revenue` asks for clarification.
Multiple matching existing charts also ask for clarification; unavailable charts
return a safe unsupported result. Explicit chart requests generate bounded
histogram, box, bar, scatter, line, pie, donut, or area specifications. Time series
remain observation-level displays, without temporal aggregation or forecasting.

Only stored-original data is addressable; cleaned results are not persisted by
earlier phases. No dashboard redesign, PDF change, evaluation framework, production
hardening, fine-tuning, external deployment or autonomous agents are included.
Phase 14 evaluates these contracts using the [offline evaluation suite](evaluation/README.md).

## Verification

Use the normal project checks:

```sh
uv run pytest --cov
uv run ruff check .
uv run ruff format --check .
uv run mypy backend
```

From `frontend`, run `npm test`, `npm run lint`, `npm run typecheck`,
`npm run format:check`, and `npm run build`. Use `npm.cmd` in PowerShell if the
PowerShell npm shim is blocked by execution policy. OpenAPI-generated types and
runtime validators include the new result and DSL models.

The existing isolated browser setup now also writes `ask.xlsx` with synthetic
native numeric revenue, region and datetime columns. Run `npm run test:browser`
against the documented localhost servers. The Ask flow verifies missingness,
exact grouped averages, evidence, an actual Plotly chart, clarification,
unsupported forecasts, no page overflow, unchanged profiles and no browser errors
on desktop/tablet/mobile. It scrolls to the chart before checking Plotly because
the shared renderer intentionally loads charts near the viewport. The existing
upload/report/dashboard/PDF browser checks remain in the suite.

Backend tests cover every operation/aggregation, closed DSL fields, malformed
requests/provider JSON, schema/type/identifier restrictions, scope, limits,
null/nonfinite results, deterministic ordering, unchanged input frames/files and
artifacts, prompt-injection fixtures, safe logging, provider timeout/failure and
suppression of invented narrative values. A regression compares uncached Ask
charts with Phase 7 output under nondefault visualization settings. Frontend tests
cover all answer forms, evidence, clarification, unsupported/provider states,
bounded JSON responses, pending/error/retry and navigation cancellation.

Backend verification on 2026-09-19: **759 tests passed**, **97% overall coverage**
and **97% Ask package/API coverage**. Ruff passed, 148 Python files passed formatting,
and strict mypy passed for 127 source files. Frontend: **137 tests passed**, ESLint,
TypeScript, Prettier and production build passed. Two existing Starlette/AnyIO
deprecation warnings remain visible; no failing checks were suppressed.

The final Playwright run passed **15/15 workflows**, including Ask and all existing
upload/report/dashboard/PDF flows on desktop, tablet and mobile. The first mobile
Ask check was corrected to scroll to the lazy chart before asserting that Plotly
had loaded; renderer behavior was preserved. Grouped-answer screenshots were
visually inspected at all three viewport sizes for legible tables/evidence and
contained layout. Synthetic data confirmed East = 509 and West = 8.5 for mean
revenue, with 2 and 18 finite observations respectively. Test servers were stopped
and normal frontend proxy configuration was restored to port 8000.
