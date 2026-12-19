# Phase 7: Visualization Engine

> Historical Phase 7 design and fixtures. Current selection, chart types, CSV
> plotting interpretation, limits, and integrations are documented in
> [Visualization Intelligence](visualization-intelligence.md). The first-fit
> selection policy and six-type limitation below have been superseded; existing
> chart identities and native rendering conventions remain compatible.

Phase 6 calculates analytical statistics. Phase 7 consumes those statistics and
the matching DataFrame to generate deterministic Plotly chart specifications.
Phase 8 Insight Engine is not implemented. There is no frontend, dashboard state,
chart editing, report/PDF export, forecasting, causal analysis, or LLM integration.

## API and cleaned-data integration

`GET /datasets/{dataset_id}/visualizations` returns a `VisualizationReport` with
dataset identity, explicit `source`, row/column counts, generated charts, bounded
omission details, total omission counts, configuration, and summary. Unknown UUIDs
return 404; malformed UUIDs and supported validation failures return 422 using
existing conventions. Empty/unsuitable datasets return 200 with zero charts.

The route uses existing dataset resolution; this application has no authentication
or ownership layer to add or bypass. It loads once and obtains EDA once. Settings
for visualization category depth and correlation threshold are passed to its EDA
instance; the existing `/eda` route and Phase 0–6 behavior are unchanged.

**GET currently uses `source=original`.** Phase 4 cleaned outputs are transient.
Calling the cleaning endpoint does not update the original or create a cleaned
registry entry. Use the internal service for the actual cleaned result:

```python
output = cleaning_service.clean(dataset_id, explicit_plan)
eda = eda_service.analyze_cleaned(output)
charts = visualization_service.generate_cleaned(output, eda=eda)
```

`generate_frame(frame, dataset_id=..., eda=...)` supports independently supplied
DataFrames. EDA is computed only when omitted. Supplied EDA must describe the same
dataset, source, and immutable snapshot; shape/header checks do not detect every
same-shape stale value change. Reusing an EDA report with a higher correlation
threshold or shallower category list can yield fewer charts/categories; no hidden
recomputation expands supplied evidence.

Examples generated during live verification:
[original CSV API response](visualization-example.json) and
[cleaned result containing all six chart types](visualization-cleaned-example.json).
Every `ChartSpec` includes deterministic ID, type, escaped title, description,
reason, priority, original column references, nullable color/aggregation metadata,
evidence, warnings, sampling metadata, and `plotly_spec` (`data` and `layout`).
No figure objects, DataFrames, binary arrays, raw file content, or filesystem paths
are serialized. Chart specifications are not persisted by the application.

## Selection and chart semantics

Rules use existing semantic classifications, EDA summaries, and Pearson pairs.
Identifier columns and profiler name/UUID protections propagated through EDA
exclusions receive no charts, including missingness bars. Text/unknown/date-like
strings are not visualized directly. No conversion or cleaning is attempted.
An additional visualization-only name guard excludes credential-related tokens
(`password`, `passwd`, `secret`, `secrets`, `credential`, `credentials`, `token`,
`tokens`, `authorization`, `cookie`, `session`), including camel/snake-case names.
It reports `sensitive_column_excluded` without changing semantic types. This is
conservative protection for recognizable names, not a detector of secrets embedded
in arbitrary innocuously named categories; selected category values remain visible.

| Type | Selection and representation |
| --- | --- |
| `histogram` | Eligible numeric data, at least 3 finite observations, varying finite min/max, missingness below 80%, no representation failure. Full finite data is aggregated using equal-width bins; bin count is ceil(sqrt(finite_count)), clamped to 5–50. Plotly bar traces render precomputed counts with explicit edges/widths. The last bin includes its upper edge. This is not a sampled raw-value histogram. |
| `box` | Same numeric eligibility. Reuses EDA q1/median/q3 with finite min/max whiskers. These are explicitly **min/max whiskers, not Tukey fences**. No individual points are emitted, and no outliers are removed. |
| `bar` | Repeated categorical/boolean values with at least two observed categories, cardinality at most 20, and uniqueness ratio below 0.9 when at least 3 observations exist. Reuses available top EDA counts; at most 10 displayed categories. Missing values are not invented categories. No Other grouping or normalization. |
| `scatter` | Only existing EDA strong Pearson pairs meeting the visualization threshold and minimum pair count. Both measures must pass numeric suitability and EDA correlation exclusions. Self/mirrored pairs are suppressed. Only finite paired coordinates are rendered. |
| `line` | Native datetime with a nonzero, representable range and no datetime summary warning, paired with suitable numeric data. Requires at least 3 valid pairs and 2 distinct paired timestamps. Stable timestamp sorting retains source order among duplicate timestamps. No temporal aggregation or trend/seasonality claim. |
| `missingness_bar` | At least one non-identifier column with actual missing observations. Uses EDA counts and percentages, sorted by missing percentage descending, count descending, then column name. Displays at most 30 columns. |

Constant, sparse, all-nonfinite, overwhelmingly missing, high-cardinality, or
unsupported columns produce explicit omissions instead of meaningless charts.
Numerical bin edges that cannot remain distinct and finite are omitted safely.
Infinity and actual nulls are excluded only from temporary plotting data; counts
and warnings explain exclusions. Correlation describes association, not causality.

Priority order is missingness (10), numeric distributions (20), categorical bars
(30), scatter (40), then temporal lines (50). These are generation priorities, not
an overall "best chart" ranking. Numerics sort by missing count ascending, finite
count descending, then name; histogram precedes box per numeric column. Categories
sort by missing count/name; scatter uses descending absolute EDA correlation then
names; dates use name order and numerics reuse the same suitability ranking.

Family limits and the total limit are enforced **before rendering**. Histogram
and box share the numeric budget, so the default permits five complete numeric
pairs. A later family may have no slots left after higher-priority charts.
Temporal candidates consider at most the configured datetime-chart count of date
columns and five measures each; no unrestricted datetime × numeric product exists.
Omission reporting covers considered items, not every imaginary pair. Detailed
omissions are capped at 100; `omitted_details_truncated` reports the rest.

## Configuration

All settings below use the `VISUALIZATION_` environment prefix and appear in
`.env.example`. Normal operation needs no changes. Invalid ranges or crossed
min/max settings fail startup via validated `VisualizationOptions`.

| Suffix | Default | Allowed range |
| --- | --- | --- |
| `MAX_TOTAL_CHARTS` | 30 | 0–100 |
| `MAX_NUMERIC_DISTRIBUTION_CHARTS` | 10 combined | 0–100 |
| `MAX_CATEGORICAL_CHARTS` | 10 | 0–100 |
| `MAX_SCATTER_CHARTS` | 10 | 0–100 |
| `MAX_DATETIME_CHARTS` | 10 | 0–100 |
| `MAX_MISSINGNESS_COLUMNS` | 30 | 1–100 |
| `TOP_N_CATEGORIES` | 10 | 1–20, at most MAX_CATEGORIES |
| `MAX_CATEGORIES` | 20 | 2–100 |
| `MAX_LABEL_LENGTH` | 64 | 8–128 display characters before HTML escaping |
| `STRONG_CORRELATION_THRESHOLD` | 0.7 | >0, ≤1 |
| `MAX_SCATTER_POINTS` | 5000 | 2–10000 |
| `MIN_HISTOGRAM_BINS` | 5 | 2–100, at most MAX_HISTOGRAM_BINS |
| `MAX_HISTOGRAM_BINS` | 50 | 2–100 |
| `MAX_LINE_POINTS` | 5000 | 2–10000 |
| `MAX_NUMERIC_MEASURES_PER_DATETIME` | 5 | 1–20 |
| `MAX_OMITTED_CHARTS` | 100 | 0–200 |
| `MINIMUM_OBSERVATIONS` | 3 | ≥3 |
| `MAXIMUM_MISSING_PERCENTAGE` | 80 | >0, ≤100; exclusion uses ≥ |
| `NEAR_UNIQUE_RATIO` | 0.9 | >0, ≤1; categorical exclusion uses ≥ |

Phase 6 retains its own maximum 100 correlation columns. Phase 7 never recomputes
correlations to evade that limit. Category labels may already be truncated at
Phase 6's 64-character limit; increasing the visualization display limit does
not recover source labels. Stable rank-based axis keys preserve separate bars
even if rendered labels collide. The report warns about truncation/collisions.

## Sampling, safety, and Plotly

Scatter uses evenly spaced positions over eligible finite pairs in source row
order. Lines use evenly spaced positions **after stable timestamp sorting**.
Both retain endpoints, cap point counts, and disclose population/sample sizes,
`sampling_applied`, and method. This is deterministic selection, not a statistically
representative sample. Lines connect displayed observations across omitted missing
values or skipped positions; they do not interpolate or summarize missing periods.
Duplicate timestamps are not aggregated and can create vertical segments.

All chart construction is fixed Python code. No eval/exec, dynamic expressions,
uploaded scripts, arbitrary filesystem access, environment disclosure, or LLMs
are used. Selected numeric/date coordinates and bounded category labels are chart
data and intentionally visible; unrelated columns, raw prose, IDs, and file bytes
are not embedded. Full column references in metadata preserve identity: future
clients must render these as text, never inject metadata as HTML or executable code.
Plotly-facing labels are truncated and HTML-escaped, and hover templates are static.

Plotly validates every figure before JSON conversion. Input/output finite checks
prevent NaN/Infinity leakage; trace UIDs are removed and only ordinary JSON lists
and scalar values are emitted. Plotly supports direct quartile/fence box inputs
([box reference](https://plotly.com/python/reference/box/)); serialization uses its
validated [to_json API](https://plotly.com/python-api-reference/generated/plotly.io.to_json.html).
The dependency is `plotly>=6,<7`, locked to 6.9.0, with transitive Narwhals 2.26.0.
No frontend or static-image export dependency was added.

## Performance and verification

Visualization selection scans EDA metadata and its already bounded pair list.
Only accepted charts inspect source columns. Histograms scan one numeric column;
box/category/missingness charts reuse summaries. Scatter scans two columns for a
finite mask; lines scan two columns and sort valid pairs. These temporary arrays
can scale with row count, but no full DataFrame copy or unlimited output is made.
Only up to the configured point cap is serialized. Per-chart numeric arrays may
be rebuilt for different accepted pairs; they are not retained for every column.
Plotly figures are created one chart at a time, with an empty template to avoid
large embedded defaults. No chart file or storage abstraction is introduced.

Measured local visualization-only checks (EDA excluded; not timing guarantees):

| Fixture | Output | Generation time |
| --- | --- | --- |
| 20,000 rows × 4 numeric columns | 12 charts, 39,790 bytes | 0.058 s |
| 20,000 rows × 4 categorical columns | 4 charts, 7,206 bytes | 0.011 s |
| 500 rows × 110 numeric columns | 12 charts, 37,124 bytes | 0.075 s |
| 30,000 rows × 2 correlated columns | 5 charts, 15,123 bytes | 0.017 s |

Those tests use total cap 12 and scatter cap 250, assert report size below 500 KB,
and enforce family/point/omission limits without machine-specific timing gates.
The full suite passes 458 tests with 97% coverage; Ruff, formatting, and mypy pass.
Live CSV and XLSX checks exercised upload → profile → quality → cleaning-plan →
explicit clean → EDA → visualizations. Each cleaned result generated 9 charts
covering all six types. Repeated output was identical and snapshots confirmed
original/cleaned frames, uploaded bytes, profiles, quality, plans, audits, and EDA
were unchanged. Test servers stopped and temporary files were removed.

Intentionally deferred: persisted cleaned/chart outputs, browser UI, dashboard
builder, user chart editing, date parsing, aggregation of duplicate timestamps,
representative random sampling, chart recommendations from AI, statistical
significance, forecasts, causal claims, report/PDF export, and Phase 8 insights.
