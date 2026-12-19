# Phase 6: Automated EDA

Phase 6 is analytical computation. [Phase 7](visualizations.md) consumes its results
to generate visualization specifications without changing EDA behavior.
EDA never cleans, approves a cleaning decision, renders a chart, or calls an LLM.

## Inputs and API

`GET /datasets/{dataset_id}/eda` returns `EDAReport`, version `phase6-v1`.
It resolves the existing dataset service, loads once, and profiles the exact
DataFrame being analyzed once. Unknown datasets return 404; malformed UUIDs and
unsupported profile input retain the existing 422 error conventions.

**The GET endpoint currently analyzes the stored original** (`source=original`).
Phase 4 returns transient cleaned DataFrames but does not persist them. Calling
`POST /datasets/{id}/clean` therefore does not change what GET EDA analyzes.
No implicit cleaning or second storage system has been introduced.

Internal integration accepts the actual Phase 4 result:

```python
cleaned_output = cleaning_service.clean(dataset_id, explicit_plan)
report = eda_service.analyze_cleaned(cleaned_output)
# report.source is "cleaned"; only the supplied cleaned frame is analyzed.
```

Alternatively, `eda_service.analyze_frame(frame, dataset_id=dataset_id)` produces
`source=supplied`. `EDAEngine(options).analyze(frame, dataset_id=dataset_id)` works
without storage. Dataset ID may be null for an unregistered supplied frame.
Reports are not cached or persisted by these services.

Complete examples from live verification:
[CSV original](eda-example.json), [XLSX original](eda-xlsx-example.json),
and [explicit cleaned XLSX result](eda-cleaned-example.json). The example original
has four rows; the separately cleaned result has three and no missing cells.

## Implemented analyses

Numeric analysis reuses the profiler's count, finite count, mean, median, sample
standard deviation (`ddof=1`), min/max, quartiles, IQR, skewness, infinity counts,
representation limits, and IQR outlier summary. Additional calculations provide
p01, p05, p95, p99 and finite zero/negative/positive counts. p25/p50/p75 reuse
the profiler's quartiles/median. Quantiles use linear interpolation; one finite
observation yields that value at every percentile, and no finite observations
yield null. Small-sample quantiles are descriptive, not reliable tail estimates.

Sign counts exclude actual nulls, positive/negative infinity, and unrepresentable
values. Infinity counts remain visible in the original profile statistics; EDA
does not replace them in the source. If a column has unrepresentable values,
additional statistics and correlations are unavailable with a reason; base
statistics may still describe its representable subset. Arithmetic uses finite
float64, not arbitrary precision. Undefined results serialize as null.

Distribution classes are `approximately_symmetric`, `right_skewed`, `left_skewed`,
`constant`, `insufficient_data`, and `unavailable`. Fewer than two finite values
are insufficient; two or more equal values are constant. Otherwise skewness must
be available (normally at least three values). Absolute skewness below 0.5 is
approximately symmetric; other signs determine skew direction. This is explicitly
a heuristic, never a claim of normality, heavy tails, or defective data.

Categorical and boolean summaries reuse bounded profiler frequencies: unique and
missing counts, non-null count, top labels/counts/percentages, top-category share,
and omitted-category count. Percentages use non-null observations. Labels are
limited to 64 characters with truncation markers; ties retain first appearance.
No normalization or entropy calculation is performed. Rendered/truncated labels
can collide; they are display values, not reliable group keys.

Native datetime analysis reuses JSON-safe min/max, range seconds, count, warnings,
and missingness. Date-like strings remain candidates and are not converted.
Text analysis reuses min/max/mean length and adds median length, empty-string count,
and nonempty whitespace-only count. It reports counts rather than raw text.
The profiler's semantic types remain authoritative: an empty categorical dtype
may be classified unknown, and sufficiently long strings are text. Such columns
still appear in feature-type, missingness, and correlation-exclusion metadata.

Dataset metadata includes row/column counts, per-type counts and column lists,
duplicate count, total and per-column missingness, and analytical availability
flags. Identifier name/UUID signals protect columns even when low coverage or
uniqueness prevents a full identifier classification. Protected columns retain
metadata but are excluded from numeric/category/text/date analyses and correlation.

## Correlations and relationships

Pearson is the only implemented correlation method. Numeric semantic columns are
eligible; identifiers, booleans, text, categories, unknowns, and date candidates
are excluded with reasons. Numeric representation failures also exclude columns.
Columns sort by name. Only the first configured maximum participate; every omitted
column is explicitly listed with `correlation_column_limit`.

The matrix is symmetric and includes pairwise finite observation counts. A cell
is null with fewer than three paired finite observations or zero paired variance,
including constant diagonals. One eligible nonconstant column can have a valid
diagonal but produces no relationship pairs. Zero eligible columns produces an
empty matrix. Temporary arrays are scaled and centered per pair to reduce overflow;
Pearson still has normal floating-point precision limits. Pairwise deletion is
analytical only, and different pairs can use different observations.

Strong pairs have absolute coefficient at least 0.7, contain method, coefficient,
sample count, and strength, and exclude self-pairs and mirrored duplicates.
They sort by descending absolute strength, then column names. `relationships`
contains these numeric pairs. Statistical association is never called causal or
statistically significant. No sample-size significance correction is performed.

Categorical/numeric group summaries are explicitly **deferred**; the report's
`grouped_relationships_status` says so. No Cartesian product of category and
numeric columns is computed. Spearman, entropy, coefficient of variation,
seasonality, significance/normality tests, and feature-importance ranking are
also deferred.

## Configuration and findings

`EDAOptions` is a frozen, validated internal model; no query-time tuning is exposed.

| Option | Default | Allowed range |
| --- | --- | --- |
| `top_n_categories` | 10 | 1–20 |
| `max_correlation_columns` | 100 | 1–100 |
| `minimum_correlation_pairs` | 3 | At least 3 |
| `strong_correlation_threshold` | 0.7 | Greater than 0, at most 1 |
| `symmetric_skewness_threshold` | 0.5 | Positive |
| `dominant_category_percentage` | 80 | Greater than 0, at most 100 |

Finding types emitted are distribution, correlation, categorical concentration,
missingness, and cardinality. All are informational and include finite scalar
evidence. Messages do not expose category labels or raw text. IDs combine the
finding type with SHA-256 of the ordered column-name tuple; ordering is fixed by
type, columns, and ID. There are no random IDs or timestamps. High skewness,
concentration, and cardinality are descriptive observations, not quality judgments.

## Performance and immutability

Each HTTP request performs one load and one profiler invocation. Profiling itself
uses multiple column scans for types/statistics, plus full-row duplicate detection.
EDA reuses those outputs instead of recomputing moments, category frequencies,
quartiles, datetime ranges, or base text lengths. It profiles supplied cleaned
frames afresh so original-profile statistics cannot become stale analytical input.

Additional passes per eligible numeric column build one temporary float array,
compute four tail quantiles, and perform three sign comparisons. Text columns add
length and whitespace passes. No full DataFrame copy is made by EDA. At most 100
numeric arrays are retained for correlation; each pair requires a finite mask and
temporary centered arrays. Correlation costs O(rows × selected_columns²), with at
most 5,050 upper-triangle cells and 4,950 strong pairs at the default maximum.
Grouping costs are zero because grouped analysis is deferred. Findings and
category output are bounded per column, but full profiling still scales with
dataset size. There is no streaming, sampling, or background execution.

Tests snapshot original and cleaned DataFrames, profiles, quality reports, dataset
metadata, and stored bytes. They verify one load/profile, prohibit automatic
cleaning, test finite JSON, exact repeatability, nullable types, extreme numbers,
small samples, empty/constant data, privacy limits, and correlation exclusions.
Live CSV/XLSX checks exercise profile → quality → plan → explicit clean → EDA,
including cleaned internal results and the explicitly labeled original GET result.
The server and temporary files are removed after verification.

Phase 6 itself added no dependencies, visualization libraries, frontend, LLMs, or
storage infrastructure. Phase 7 now adds a separate Plotly visualization layer.
