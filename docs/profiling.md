# Phase 2 — Dataset Profiler & Schema Intelligence

Phase 2 does NOT clean or modify datasets. Semantic classification is an
explainable heuristic, not perfect ground truth. There are no quality scores,
imputation, deduplication, outlier handling, transformations, charts, NLP, or LLMs.

## API and standalone use

`GET /datasets/{dataset_id}/profile` returns a `DatasetProfile` with HTTP 200.
Unknown UUIDs return 404, invalid UUID strings 422, and original-file storage
failures a sanitized 500. Unsupported profile structures return 422 with
`detail.code = unsupported_profile_data`. These structures include nested cells;
the standalone profiler also requires unique, non-blank string column names.
The existing dataset CRUD and health endpoints retain their behavior.

```python
from backend.app.profiling.profiler import DatasetProfiler

profile = DatasetProfiler().profile(dataframe, dataset_id=dataset_id)
```

Application callers use `ProfilingService.profile(dataset_id)` to reuse ingestion
metadata and loading. The original filename is included when called through this
service. No path or DataFrame is returned. See [profile-example.json](profile-example.json)
for a complete synthetic response corresponding to this XLSX-like input:

| customer_id | amount | region |
| --- | --- | --- |
| 1 | 10 | North |
| 2 | 20 | South |
| 3 | 30 | North |

The example uses object-dtype columns, as XLSX ingestion does. Its `amount` mean
and median are 20, sample standard deviation 10, Q1 15, Q3 25, and IQR 10.
`customer_id` is a potential identifier; `region` is categorical.

## Dataset metrics

- `row_count`, `column_count`, ordered `columns`, and `memory_usage_bytes` from
  `DataFrame.memory_usage(index=True, deep=True).sum()`. This estimates the loaded
  DataFrame, not file size or peak profiling/process memory.
- `missing_cell_count` and `missing_percentage` over `rows × columns`.
- `duplicate_row_count` uses full-row `duplicated(keep="first")`: a group of three
  identical rows contributes two duplicates. Percentage uses total rows. Null
  equality follows pandas. No rows are removed.
- `semantic_type_counts` includes every supported type; these counts sum to the
  column count. Identifiers are counted under identifier even if physically numeric.
- `constant_columns`, `high_cardinality_columns`, `potential_identifier_columns`,
  and positive/negative infinity counts aggregated from native numeric columns.
- `rule_version` and the exact `options` used make inference behavior reviewable.

Zero-denominator percentages are 0. Direct profiling of empty DataFrames is
supported even though ingestion rejects empty datasets. A frame with N rows and
zero columns contains N identical empty rows (N−1 duplicates when N > 0).

## Column conventions

Every column includes `pandas_dtype`, pandas' non-null `inferred_dtype`, semantic
type, inference reasons, identifier signals, `numeric_like`, row/null/cardinality
counts and percentages, and constant/all-null/identifier/high-cardinality flags.

Missingness uses pandas null semantics (`None`, NaN, NaT, pd.NA). Infinity is not
missing. Empty strings, whitespace, and literal `NA`, `NULL`, or `NaN` strings are
values, not nulls. This matters especially for the Phase 1 CSV loader, which
faithfully retains empty strings rather than inferring missingness.

`unique_count` excludes nulls. `unique_percentage` is unique non-null values divided
by non-null rows, multiplied by 100. Equality follows pandas; values are never
trimmed or normalized. `is_constant` means exactly one distinct non-null value,
even if some rows are null. All-null columns have zero uniques, `is_constant=false`,
and `is_all_null=true`; zero-row columns have `is_all_null=false`.

## Deterministic semantic rules

Rules are evaluated in this order:

1. Without non-null evidence, retain a native boolean/datetime/numeric dtype's
   semantic family; otherwise use unknown.
2. Native booleans, or text entirely within one case-insensitive, whitespace-trimmed
   `true/false` or `yes/no` family, are boolean. This normalization is for inference
   only; frequencies retain exact source labels. `0/1` is not inferred as boolean.
3. Native pandas datetime or Python date/datetime values are datetime.
4. String columns with a text-name token (description, comment(s), review, address,
   email, notes, message, body), or any string at least 80 characters long, are text.
5. Identifiers require at least 3 non-null values, at least 95% non-null coverage,
   at least 98% uniqueness among non-null values, and a name or UUID signal. They
   must contain native numbers or uniformly strings, not mixed primitive types.
   Name tokens are id, identifier, uuid, code, key; snake/kebab/camel names work,
   but arbitrary substrings such as `paid` do not. UUIDs must match the complete
   canonical hexadecimal pattern. Consecutive ascending/descending native integer
   values are recorded as a sequence signal but are insufficient alone: unique
   ages, salaries, and email addresses are not automatically identifiers.
6. An explicit pandas categorical dtype is categorical unless an earlier rule won.
7. Real native numeric dtypes or uniform native integer/float/Decimal object values
   are numeric. Boolean and complex values are excluded from numeric statistics.
8. Uniform string values are datetime candidates only when **all** non-null values
   parse as calendar-valid `YYYY-MM-DD` or ISO date-times with seconds, optional
   1–6 fractional digits, and optional `Z`/`±HH:MM` offset. All must agree on timezone
   awareness. Numeric timestamps, year-only strings, locale-ambiguous dates, and
   permissive date guessing are deliberately unsupported.
9. Uniform strings matching an explicit decimal/scientific-number grammar get
   `numeric_like=true` and remain text unless an earlier rule won. They are not
   parsed for numeric statistics. The grammar does not accept surrounding whitespace,
   currency symbols, thousands separators, or textual infinities.
10. Other uniform strings are categorical when they have at most 20 distinct values
    **or** uniqueness at most 20%; otherwise they are text. Remaining mixed or
    unsupported scalar values are unknown.

`is_high_cardinality` independently requires at least 20 distinct non-null values
and uniqueness of at least 90%. These named thresholds live in `ProfileOptions`
and can be overridden by standalone callers. They are heuristics, especially on
small samples. `PROFILE_TOP_N` is the environment-configurable API frequency limit.

## Numerical statistics

Native numeric columns, including numeric identifiers, receive:

- Non-null `count`, `finite_count`, positive/negative infinity counts, and
  `unrepresentable_count` for native values that cannot be represented as finite
  float64 (distinct from actual infinity).
- Mean, median, sample standard deviation (`ddof=1`), min/max, Q1/Q3 using linear
  interpolation, and IQR (`Q3−Q1`).
- Adjusted Fisher–Pearson sample skewness for at least three finite, nonconstant
  observations. Skewness is null for constant or too-small samples; sample standard
  deviation is null for fewer than two finite observations. Constant columns with
  sufficient observations have standard deviation and IQR zero.

All numeric statistics use finite, representable values only. Counts make the
exclusions explicit. No-finite-value columns have null statistics. Any undefined
or overflowing result becomes JSON null and appears in `unavailable_metrics`.
No NaN/Infinity numeric tokens are emitted. A temporary scaled float array reduces
overflow/underflow in moments; source data and dtypes are not converted or assigned.
Float64 precision applies, including approximate statistics for integers above
2^53 and Decimals. The profile never claims arbitrary-precision statistics.

## Categorical, text, and datetime statistics

Categorical and boolean columns expose top value, count, percentage, and up to
`PROFILE_TOP_N` frequency entries (default 5, maximum 20). Nulls are excluded;
percentages use non-null rows. Ties retain first appearance order, including for
pandas categorical dtypes. Unobserved categorical levels are excluded. Labels
are rendered as strings and limited to 64 characters by default, with a truncation
flag. Distinct labels are not merged if truncation makes their displayed labels equal.

Text columns expose only average/minimum/maximum string length, measured in Python
characters. There are no text values, samples, or embeddings in text statistics.
Mixed unknown columns receive common counts/flags without guesses about their
numeric or textual subsets. Identifier columns do not emit raw identifiers.

Datetime statistics contain minimum/maximum ISO strings, range in seconds, count,
and an `is_candidate` flag. Candidate parsing uses temporary values only. Aware
timestamps are summarized in UTC; naive values are not assigned an invented timezone.
Native columns mixing aware and naive datetimes retain the datetime semantic type
but return null extrema/range with `mixed_timezone_awareness`. Unrepresentable
ranges are null with a warning. Empty datetime columns have null extrema/range.

## Read-only behavior, performance, and limitations

Tests compare complete DataFrames (values, index, dtypes, categories, attributes)
before and after profiling and compare stored files byte-for-byte and by SHA-256.
The service uses the existing loader once per request; no registry metadata is
changed. Repeated profiles are compared for deterministic serialized output.

Calculations cover all rows without sampling, correlations, or pairwise column
operations. Per-column temporary arrays/count tables avoid copying the whole
DataFrame. Exact distinct counts, duplicates, quantiles, and frequencies still
need memory and CPU proportional to dataset/cardinality sizes. Bounded frequency
payloads do not bound working memory. Large-scale/background profiling is future work.

Profiles are not cached or persisted. Memory estimates and floating-point results
can differ across Python/pandas versions or platforms; determinism assumes the
same data, options, and environment. No extra dependencies were introduced.

The existing local filesystem, single-process in-memory registry, and lack of
authentication/persistence remain. Classification does not identify every semantic
or sensitive field: category summaries intentionally expose bounded labels, so
profiles should be treated as dataset-derived information. CSV numeric strings are
not numerical measurements yet; a future controlled conversion step can address
that without weakening the Phase 2 read-only guarantee.

Nested objects, nonstandard formula objects, duplicate/non-text headers are rejected
by the standalone profiler. Scalar mixed data, complex numbers, durations, and
other unsupported semantic families remain unknown without numerical summaries.
Quality scores are provided separately by the [Phase 3 quality engine](quality.md),
not by the profile endpoint. No data cleaning is performed.

## Additive Phase 3 outlier measurements

`numeric_statistics.outliers` adds method (`iqr`), multiplier (1.5), eligible finite
count, fences, count, percentage, and assessment status. Existing fields are retained;
the optional block defaults to null when reading older serialized profiles.

The profiler reuses its temporary scaled finite array and existing Q1/Q3/IQR.
For at least four finite observations with positive IQR and finite representable
fences, it counts values strictly below `Q1 − 1.5×IQR` or above `Q3 + 1.5×IQR`.
Values exactly on a fence are not outliers. Percentage uses finite observations.
Counts are exact for the profiler's float64 representation; existing precision
limitations still apply. Infinities and missing values are not in this denominator.

Fewer than four finite values, zero IQR, or unrepresentable fences produce null
count/percentage with an explicit status. A zero-IQR column is not claimed to
have zero outliers. The quality engine further excludes identifiers and semantic
roles other than numeric from its outlier score. No values are changed or removed.
