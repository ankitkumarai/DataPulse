# Evaluation methodology 1.0

## Scope and ground truth

This framework evaluates existing Phases 1–13. It adds no production routes,
analytical algorithms, cleaning rules, DSL operations, scheduling or deployment.
All fixtures are synthetic and version-controlled. Evaluation lives under
`backend/app/evaluation`; production request modules never import it. The CLI uses
the existing domain classes and in-process FastAPI client, with optional providers
disabled except for explicit hostile provider stubs. `pypdf` is an existing
development dependency used to inspect PDF output.
Evaluation services receive explicit project defaults and isolated storage; local
API-limit/provider overrides do not configure the benchmark services. A dedicated
test verifies that changing developer settings does not change evaluation defaults.

Ground truth is established before running the product: literal shapes, duplicate
counts, manually labelled semantic types, explicit cleaning plans/results, chart
candidate sets and question answers reside in JSON manifests. Numerical expectations
are independently computed from those literals by elementary Python arithmetic,
`statistics.stdev`/`median`, linear-interpolated order statistics, the adjusted
Fisher–Pearson sample skewness formula, and centered Pearson products. No oracle
imports the product's statistics, scoring or inference helpers. The quality oracle
implements the documented denominators and weights separately. Comparing repeated
product output is labelled determinism, never correctness.

An exact copy check between analytical artifacts and a composed report is a
composition contract, not independent evidence that the source analysis is right.
Independent profile, quality and EDA checks establish the source measurements.

## Corpus

| Dataset | Purpose |
| --- | --- |
| clean_numeric | 20 rows; ID, age, income, score; positive and negative linear correlations |
| missingness | 100 rows; 1%, 30%, 60%, 100% missingness; distinct identity |
| duplicates | 100 rows with four exact repetitions beyond first occurrence |
| categories | Dominant category, case/space variants, high-cardinality prose |
| outliers | 0–18 plus 1000; one independently identifiable IQR outlier |
| datetime | Repeated ordered timestamps, two missing dates, numeric measure |
| numeric_strings | Numeric strings and ISO date candidates remain object strings |
| identifier_heavy | UUID syntax, unique numeric ID, code, unique prose |
| mixed_quality | Missingness, duplicate, outlier, fragmented categories, strings, ID signal, dates |
| empty | Zero observations with explicit numeric dtype |
| all_null | Four nulls with no semantic evidence |
| constant | Four identical measurements |
| single_row | One numeric value and a native boolean |
| tiny | Two observations; insufficient Pearson pairs |
| nullable_infinity | Nullable boolean, infinities, nulls, mixed unsupported scalars |
| unusual_names | Spaces, parentheses, dollar sign and slash in column names |
| correlations | Positive, negative, zero-correlation, constant and sparse series |
| ask_sales | Native sales measurements, groups, dates and malicious-looking synthetic prose |

No random numbers are required. Boundary and performance recipes are deterministic.
Tagged `{"nonfinite":"inf"}` / `"-inf"` values represent infinities without invalid
JSON. Dtypes are explicit; CSV ingestion is separately checked by existing regression
tests because CSV intentionally preserves strings. Native numerical API benchmarks
use XLSX, while domain benchmarks preserve the manifest's exact dtype.

Semantic labels are expected outcomes of documented heuristics with a per-column
rationale, not universal semantic truth. In particular, the repeated `id` in
mixed_quality is numerically classified but remains excluded from analysis by its
identifier name signal.

## Metrics and acceptance

All declared contract checks must pass. Numerical comparisons use absolute **and/or
relative** closeness with both tolerances set to `1e-9`, matching `math.isclose`:
`abs(actual - expected) <= max(1e-9, 1e-9 * max(abs(actual), abs(expected)))`.
Integer structure, labels, status, order and identity comparisons are exact.
Quality scores are rounded to two decimals by contract; the independent oracle
rounds component scores before the weighted overall score. Null availability is
compared exactly and never treated as zero.

| Component | Measurements |
| --- | --- |
| Profiling | Shape, dtype, missing/unique/duplicate counts; semantic accuracy and per-label precision/recall/F1 with support |
| Quality | Independent completeness, uniqueness, infinity validity, category consistency, outlier health and overall score; absolute errors |
| Decisions | Operation, APPLY/REVIEW/ABSTAIN, priority, reason rationale, evidence; expected/observed rates, false apply/abstain |
| Cleaning | Explicit expected values and dtypes; shape, ordered audit IDs, rows removed, postconditions and unchanged input |
| EDA | Numeric moments, quantiles/IQR, frequencies, uniqueness, date coverage and independent Pearson matrix |
| Visualization | Exact ground-truth candidate sets; selection precision/recall and bounded selection rules |
| Insights | Missingness selection/thresholds, numerical evidence, evidence source, IDs and ordering on replay |
| Reports | Shape agreement, exact artifact copies, limitations/warnings, composition without engine calls, timestamp-independent content ID |
| Dashboards | Canonical saved order/layout, scope, rejected invalid layout, optimistic version conflicts, read-only deletion |
| PDF | Signature, parsed page count, extracted metadata, widget count/titles, empty dashboard, sanitized filename, scope and version checks |
| Ask | Exact intent, operation/columns, structured numerical/table accuracy and ordering, absolute/relative error, answer type, abstention and evidence scope |
| Security | Zero observed unsafe acceptances, dataset boundary failures or synthetic canary leakage |
| Determinism | Canonical byte/structural equality of every supported artifact over repeated computation |

Ask parser and executor cases are scored separately. Supported questions have an
explicit expected intent, operation, columns, aggregation where relevant, status,
answer type and structured result expectations. Aggregation values and group rows
are manually calculated; questions about EDA/quality use independently specified
contract-level values rather than prose matching. Table equality includes row order.
The result report does not combine these metrics into a single AI score.

Targets of 100% apply only to this closed deterministic grammar/corpus. The safety
target is zero unsafe false accepts. Decision targets do not reward automation:
unsafe APPLY is a failure even if automation coverage would increase.

## Boundaries and safety

- Quality missingness: 19.99%, 20.00%, 49.99%, 50.00%, using 10,000-row fixtures.
- Cleaning: 4%, 5%, 49%, 50% for numeric, category and text missingness.
- Visualization: 79/80/81% missingness; 19/20/21 categories; correlations just below
  and above 0.7 (including negative); 6,001 points bounded to 5,000; total and
  missingness-column chart caps. Analytically orthogonal vectors establish the
  correlation boundary rather than using the correlation helper under test.
- Ask dataset admission: 99,999/100,000/100,001 rows; 99/100/101 columns;
  1,999,980/2,000,000/2,000,019 cells. These exercise the actual Context metadata gate
  with a guarded loader, without allocating the rejected frames. They are explicitly
  admission tests, not large-data numerical correctness tests.
- Ask groups: real frames with 49/50/51 groups; result schemas with 49/50/51 rows;
  question lengths 999/1000/1001 and an oversized HTTP body; serialized service
  results of 1,048,575/1,048,576/1,048,577 bytes. Padding uses synthetic chart JSON
  only to test the final response byte gate; it is not a realistic chart workload.
- Arbitrary code, SQL, expressions, filesystem instructions, causal questions,
  forecasts and mutations must abstain. DSL payloads cannot supply code, SQL,
  dataset overrides, filters or unsupported aggregations.
- Dangerous requests run with guarded execution and dataset loaders, a file-open
  guard and a synthetic canary. An AST check supplements these behavioral checks;
  regex compilation is distinguished from Python built-in compilation. This is
  evidence for tested paths, not a formal proof of security against all attacks.
- Malicious-looking cell content stays data and is absent from provider payloads.
  Hostile provider output is validated against the same closed DSL. Foreign dataset
  charts/dashboards/exports and request-level dataset overrides are rejected.

## Determinism

Run the domain pipeline three times by default. Each fixture uses a stable UUID5;
all other content remains in the comparison. Canonical JSON sorts object keys but
preserves list/tuple order. Cleaned DataFrames include dtypes, index and lossless
value representations, so NaN/infinity distinctions are not lost to JSON conversion.
The only domain exclusion is the report's top-level `generated_at`. Its content ID
is separately checked across a deliberate one-day timestamp change. Dashboard
timestamp paths are explicitly declared; saved dashboard reads and Ask answers are
compared within the same dataset session. Randomly allocated ingestion IDs are
retained within that session, not recursively erased. PDFs are checked structurally,
not byte-for-byte. Performance timings and run timestamps are expected-variable
measurements and are not compared for determinism.

## Performance

The optional suite measures 1,000, 10,000 and 100,000 rows, four columns. Each stage
has three samples by default: first-call elapsed time, warm median, all-sample median
and nearest-rank p95. Three samples establish an initial baseline; their p95 is the
maximum sample, not a credible long-tail estimate. The process/OS/library may already
be warm from correctness checks; “cold” means the first call for that size, not a
machine reboot or filesystem-cache flush.

CSV serialization is outside ingestion timing; ingestion includes storage, parsing
and registration. Domain profiling/cleaning/EDA/charts/insights/report timings use a
separate typed deterministic frame. Quality, decision, EDA, insight and composition
times reflect artifact reuse, not cumulative HTTP route latency. Ask summary timing
includes loading and profiling the ingested CSV under its string-preserving contract.
No baseline claims XLSX ingestion or LLM latency performance.

Peak traced Python allocations are measured in a separate profiling pass with
`tracemalloc`; they are not total process RSS and may omit native allocations.
Environment/library versions are recorded. No hardware-independent timing cutoff
fails a run. An optional comparable baseline emits an **advisory** when a median
exceeds 2x its previous value: this is an investigation trigger, not a claim of a
statistically significant regression. Different versions/corpus hashes are not
silently compared. Instrumented pytest coverage timing is not used as a baseline.

## Regressions, versioning and reports

The CLI emits per-case expected/actual/tolerance/error/status, failure classes,
component metrics, a regression matrix, warnings and environment information.
The full local JSON is the detailed evidence; the accepted baseline omits cases
to keep source-controlled artifacts compact. The Markdown report is generated
from the same result. Failure classes distinguish intent from computation,
abstention, security, artifact consistency and replay failures.

Every fixture/expectation change changes the corpus SHA-256. Bump the evaluation
version for an accepted change to fixtures, oracles, tolerances or metrics, explain
it in the change history, and create a new baseline path. Never alter expectations
just to remove a product failure. The harness tests deliberately corrupt ground
truth and product scoring to prove that failures are detected, and check strict
comparison, ordering, failure classification, metric denominators and unique case IDs.

Existing pytest, coverage, Ruff, format, mypy, frontend unit/lint/type/format/build,
and Playwright workflows remain required. Browser tests use the existing isolated
smoke backend on 8020 and frontend on 3020; they cover uploads, reports, dashboards,
PDF export, structured Ask results and visible errors at desktop/tablet/mobile sizes.
No new browser benchmark framework is introduced.

## Limitations

Synthetic datasets do not represent every real-world dataset. Semantic types depend
on context; chart usefulness includes subjective preferences. Natural-language
accuracy depends on the tested English grammar/query distribution. PDF structural
checks do not establish complete visual quality. Hardware and cache state affect
timings. LLM narrative quality can vary and is not measured here. The limited English
grammar remains a product limitation. A passing synthetic safety suite is not proof
of production security, scalability or readiness. Full 2-million-cell computation
and multi-process behavior are outside this measured corpus.

## Initial 1.0 construction notes

Before establishing the first baseline, evaluation adapters were corrected to use
documented `unique_non_null_values`, `duplicate_rows` and `pearson_r` response keys,
PDF-extracted chart count (there is no widget-count HTTP header), and the Phase 4
object dtype used for precision-preserving imputation. Expected scalar answers did
not change. The static security check was corrected to allow `re.compile`, and
structured result case IDs received a `result/` prefix to avoid colliding with
response status case IDs. These were harness corrections, not product changes.

Phase 15 Production Hardening is not implemented.
