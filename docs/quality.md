# Phase 3 — Data Quality Engine

The engine transforms `DatasetProfile` evidence into a deterministic, read-only
`DatasetQualityReport`. Scores are **engineering heuristics, not a universal
statistical standard or scientifically validated measure**. They are screening
indicators, not authorization to clean data or proof that observations are invalid.
Phase 4 is not implemented.

## API and report contract

`GET /datasets/{dataset_id}/quality` returns HTTP 200 and a report. Unknown datasets
return the existing 404 `dataset_not_found`; malformed UUIDs return FastAPI's 422.
Existing 500 storage errors and 422 unsupported-profile errors retain their safe
response conventions. The route accepts only a dataset ID, never a filesystem path.

[quality-example.json](quality-example.json) is a complete synthetic live API
response. It includes:

- Dataset ID, quality rule version, and source profiler rule version.
- Overall score/status/formula and the number of assessed dimensions.
- Five dimensions with score, status, configured/effective weight, formula,
  explanation, measurable indicators, and issue count.
- Stable issues, recommendations linked by issue ID, severity counts, and summary.

Issues contain `id`, `dimension`, `category`, `severity`, `title`, `message`,
`column_name`, `metric`, `value`, `threshold`, `affected_rows`,
`affected_percentage`, `affects_score`, and a recommendation. Thresholds use the
same unit as the issue metric. Uncertain schema issues leave affected rows null
instead of inventing an invalid-row count. Per-column affected rows are not summed
into a dataset-wide distinct affected-row count; cells can overlap across columns.

Categories are completeness, uniqueness, validity, consistency, outlier, and schema.
Severity is critical, warning, or info. All issues have investigation recommendations;
no recommendation performs an action. IDs are `rule:dataset` or
`rule:column:{percent-escaped column name}`. They do not use random UUIDs or severity
as identity. Ordering is critical/warning/info, category, column, then ID. No timestamp
is generated, so the entire report JSON is repeatable for the same profile.

No category labels, text samples, DataFrames, or internal paths are included in the
quality response. Column names are retained to locate issues. Category normalization
is only a temporary comparison of profile labels; it never updates stored values.

## Scoring formulas and weights

For a dimension with evidence:

```text
score = round(100 × (1 − affected_count / evaluated_count), 2)
```

| Dimension | Configured weight | Affected count | Evaluated count |
| --- | --- | --- | --- |
| Completeness | 0.30 | Missing cells | Rows × columns |
| Uniqueness | 0.20 | Full-row repetitions after the first | Rows, if columns exist |
| Validity | 0.20 | Positive and negative infinities | Non-null native numeric cells, excluding unrepresentable finite values |
| Consistency | 0.15 | Non-dominant occurrences within potential case/whitespace variant groups | Observed, untruncated, unambiguous top-category occurrences |
| Outlier health | 0.15 | Potential IQR outlier cells | Eligible finite cells in assessed numeric, non-identifier columns |

Configured weights sum to 1 and live in `quality/scoring.py`. With no eligible
evidence, a component has `score=null`, `status=not_assessed`, effective weight 0.
There is no substitution of a perfect score for missing evidence. The other weights
are renormalized using their configured weights:

```text
effective_weight = configured_weight / sum(configured_weights_of_assessed_dimensions)
overall_score = round(sum(component_score × effective_weight), 2)
```

The overall uses the displayed, two-decimal component scores; effective weights
retain full precision. All five configured weights are always exposed. If no
dimensions can be assessed, overall score is null with status not_assessed. Empty
and zero-column datasets are handled this way. A single observed row can have a
valid completeness/uniqueness score but insufficient outlier evidence.

For component scores 100, 90, 80, 70, 60 respectively, the overall score is 83.50.
Dropping completeness to 0 reduces it to 53.50. These arithmetic results do not
establish scientific calibration. A high score from only two assessed dimensions
does not establish good numeric validity or consistency. Summaries explicitly state
coverage. Critical issues remain visible even if the weighted overall status is good.

| Score | Presentation status |
| --- | --- |
| 90–100 | excellent |
| 75–<90 | good |
| 60–<75 | needs_attention |
| 40–<60 | poor |
| 0–<40 | critical |
| Undefined | not_assessed |

## Severity and rules

Thresholds are centralized in `quality/rules.py`; percentages are on the 0–100 scale.

| Signal | Informational | Warning | Critical |
| --- | --- | --- | --- |
| Column missingness | >0–<20% | 20–<50% | ≥50%, including all-null columns |
| Full-row duplicate percentage | >0–<5% | 5–<20% | ≥20% |
| Each infinity sign, per column | — | >0–<5% of non-null values | ≥5% |
| Non-null unknown semantic columns | <20% of all columns | ≥20% | Never solely for ambiguity |
| Potential IQR outliers | >0–<1% of eligible finite values | ≥1%; ≥5% gets added investigation wording | Never automatically |
| Potential category fragmentation | — | Any observed distinct label variants | Never automatically |

Zero missingness, zero duplicates, zero infinities, and zero observed outliers do
not create issues. All-null columns get a distinct critical completeness issue,
not a constant-column issue or an additional unknown-type issue.

Completeness follows Phase 2 pandas null semantics. CSV empty strings and literal
`NA`/`NULL` are not counted as missing. No null inference or imputation is introduced.
Full-row duplicate count excludes the first occurrence; N identical rows produce
N−1 duplicates. No rows are removed.

Validity currently screens numeric infinity, not domain constraints. Positive and
negative counts are separate issues with percentages over that column's non-null
values. NaN is missingness, not infinity. Numeric precision limits get a warning,
but unrepresentable finite values are not mislabeled infinite/invalid or scored.

Unknown/mixed semantic types, numeric-like text, datetime candidates, and incomplete
datetime summaries communicate uncertainty without a score penalty. Numeric-like
text that is already flagged as an identifier does not trigger a conversion advisory.
Constant columns and high cardinality get informational context; neither is inherently
defective. Potential identifiers do not reduce uniqueness and are excluded from
outlier health. Skewness alone has no issue or score penalty.

## Consistency: deliberately bounded evidence

The engine examines only categorical/boolean top-N frequencies already present in
the profile. It groups distinct displayed labels by `strip().casefold()` for
comparison. For a suspected group, non-dominant occurrences equal the group total
minus its largest count. For counts 10, 3, 2 across case variants, affected count is
5, not 15. Ties do not require choosing a canonical label; only the count is used.
Messages say *potential* inconsistency because case differences may carry meaning.

Truncated labels are ignored. Distinct source types can also have identical rendered
labels (for example integer 1 and string "1"); repeated identical rendered labels
are excluded as ambiguous evidence, not invented case variants. Exclusion counts
and observed/non-null coverage are reported. Partial top-N coverage can miss other
variants; a score of 100 means no potential fragmentation within eligible observed
labels, not globally consistent data. No fuzzy matching or domain-specific category
vocabulary is assumed.

Categorical missingness is exposed as an indicator but scored only under completeness.
Constants and high-cardinality roles receive advisory issues without fixed penalties.

## Outlier measurements and performance

The profile gets an additive optional `numeric_statistics.outliers` block with
method, multiplier, finite count, fences, count/percentage, and assessment status.
It reuses existing Q1/Q3/IQR and the temporary finite numeric array. One vectorized
comparison counts values strictly outside Q1−1.5×IQR and Q3+1.5×IQR. Values on the
fences are included as inliers. This is an exact count for the existing float64
profiling representation, not a guessed prevalence from min/max alone.

At least four finite values and positive IQR are required. Small samples, zero IQR,
and unrepresentable fences return null counts with explicit status. Zero-IQR does
not mean a proven absence of extremes. The quality engine excludes identifiers and
non-numeric semantic roles even if a supplied profile contains numeric summaries.
Unavailable older profile outlier blocks are accepted as unassessed.

Outlier health aggregates cells across eligible columns, not distinct dataset rows.
Infinities and missing values are excluded from its denominator and assessed in
their respective dimensions. Large/skewed observations may be legitimate; issues
recommend investigation and never remove, replace, or automatically condemn them.

The quality service invokes the existing profiler once, which loads the dataset
once. The engine has no pandas/file access and loops over columns and bounded
top-category lists only. The extra fence comparison is linear in finite values and
does not add a second loading/profiling pipeline or full DataFrame copy. Existing
exact profiling CPU/memory limits still apply; there are no background workers.

## Read-only verification and remaining limitations

Tests cover severity/status boundaries, weights and arithmetic, empty/zero-column,
all-null, single-row, duplicated, mixed, constant, high-cardinality, infinity,
zero-IQR, skewed, partial-category, and unrepresentable cases. They verify stable
issue ordering/IDs/recommendations, strict JSON serialization, one profile/load call,
unchanged DataFrames/profiles/metadata, and unchanged original bytes/SHA-256 hashes.
All earlier-phase tests remain intact.

The five scores are limited to their disclosed evidence. There are no business-rule
constraints, cross-column consistency checks, full-vocabulary matching, semantic
ground truth, or causal decisions about cleaning. Scores can remain high while
important properties are unassessed or advisory warnings exist. Category coverage
and the number of assessed dimensions must accompany interpretation.

The project still uses local storage and a non-persistent, single-process registry,
without authentication or a database. Reports are recomputed rather than cached
or persisted. No dependencies, production infrastructure, or cleaning mechanisms
were added. Phase 3 complete; Phase 4 not implemented.
