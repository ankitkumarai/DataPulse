# Phase 4: controlled data cleaning

Phase 4 executes explicitly requested transformations. [Phase 5](decisions.md)
now generates deterministic decisions about which transformations are appropriate.
The decision endpoint never executes cleaning. There is no LLM, fuzzy matching,
semantic category merging, or automatic execution of quality recommendations.

## Operations

Each specification requires a unique `operation_id`, `operation_type`, and
caller-supplied `reason`. Column operations require `column_name`. `parameters`
may be omitted to use the documented defaults. Unknown keys, operation types,
and strategies are rejected. Plans contain at most 100 operations, in exact
execution order. An empty plan returns a separate unchanged copy.

| Operation | Parameters and behavior |
| --- | --- |
| `remove_duplicates` | `keep`: `first` (default) or `last`; exact full-row duplicates, retaining original row order/index. No subset matching. |
| `drop_all_null_columns` | `columns`: optional nonempty unique list; omitted means examine all columns. Drops only all-null columns with at least one row. |
| `drop_constant_columns` | `columns`: optional list as above; drops columns with exactly one distinct nonmissing value. All-null columns are not constants. |
| `standardize_missing_values` | `tokens`: exact representation list; `strip=true` by default, strips comparison text and tokens only. Default tokens: empty string, `NA`, `N/A`, `na`, `n/a`, `NULL`, `null`, `None`, `none`. Whitespace-only strings therefore match. |
| `normalize_whitespace` | No parameters; trims outer whitespace on strings only. Leaves case, punctuation, internal whitespace, and native numeric values unchanged. |
| `impute_numeric` | `strategy`: `median` (default) or `mean`; fills only actual missing values in native real numeric columns. |
| `impute_categorical` | `strategy`: `mode` only; ties resolved by first appearance in current row order. No invented fallback category. |
| `convert_numeric_like` | `errors`: `raise` (default) or explicit `coerce`; strict decimal/scientific strings, preserves existing missingness, rejects invalid or unrepresentable values. |
| `convert_datetime` | `errors`: `raise` (default) or `coerce`; `format`: `%Y-%m-%d` (default), `%Y-%m-%d %H:%M:%S`, `%Y-%m-%dT%H:%M:%S`, or `%Y-%m-%dT%H:%M:%S%z`; `utc=false` by default. Offset format requires `utc=true`. |
| `handle_infinity` | `policy`: `replace_with_nan` only; replaces native positive/negative infinity with missing values. |
| `clip_outliers` | `allow_identifier=false` by default; clips numeric values to Q1 − 1.5 IQR / Q3 + 1.5 IQR. |
| `remove_outlier_rows` | `allow_identifier=false` by default; removes rows outside those fences in the requested numeric column. |

CSV ingestion deliberately preserves strings and blank strings. A caller wishing
to impute CSV numbers must explicitly standardize missing tokens and convert the
column first. Native numeric operations reject text and booleans. Infinity must
be handled explicitly before numeric imputation, conversion, or outlier treatment.
`Unknown` remains a legitimate category unless explicitly listed as a missing token.

All-null numeric columns with missing cells have no usable mean/median and fail.
All-null categorical columns with missing cells have no mode and fail. Empty
numeric inputs are valid no-ops for imputation when their dtype is numeric.
Column drops do not treat zero-row columns as all-null or constant.

IQR treatment requires at least four finite values and positive, representable
IQR fences. Zero IQR, insufficient values, infinities, and unsafe numeric ranges
produce controlled errors. Missing rows are retained. Both inferred identifiers
and columns with identifier name signals are protected unless the caller explicitly
sets `allow_identifier=true`. Statistical outliers are not assumed to be errors.

## Pipeline and validation

```python
from backend.app.cleaning.models import CleaningPlan
from backend.app.cleaning.pipeline import CleaningPipeline

plan = CleaningPlan.model_validate(
    {
        "operations": [
            {
                "operation_id": "dedup",
                "operation_type": "remove_duplicates",
                "reason": "Remove exact repeated records",
                "parameters": {"keep": "first"},
            }
        ]
    }
)
output = CleaningPipeline().run(original_dataframe, plan)
cleaned = output.cleaned_dataframe
audit = output.metadata.audit_log
```

For registered uploads, use `CleaningService(dataset_service).clean(dataset_id, plan)`.
The service loads once. The pipeline copies the input, runs operations in supplied
order, validates each step, and checks final row/column accounting. Standalone
`apply_operation` also copies and validates. No step mutates its input.

Checks cover index/row counts, ordered columns, untouched values and dtypes,
expected missingness, requested conversion dtype, exact deduplication, infinity
removal, and requested IQR fences. Unexpected removal of all existing rows fails.
Explicitly dropping all columns is permitted with a warning. A later operation
targeting a dropped column fails; operations are never reordered to make it work.

Typed `InvalidCleaningOperation`, `InvalidColumn`, and `CleaningValidationError`
carry safe messages. Pydantic rejects unsupported specifications before execution.
Execution errors return HTTP 422 with `code`, `message`, `operation_id`,
`completed_audit`, and `result_committed=false`. Completed audits describe discarded
working steps, not persisted changes. No partial cleaned DataFrame is returned.
Missing datasets retain the ingestion API's 404 behavior.

## Audit and API

`POST /datasets/{dataset_id}/clean` accepts a `CleaningPlan` and returns
`CleaningResult`. It computes and discards the transient cleaned frame after
returning metadata. Internal service callers can consume the separate frame.
There is no cleaned-output persistence, download route, or database.

See [complete request](cleaning-request-example.json) and
[complete response including audit records](cleaning-example.json), generated
from a synthetic CSV against the running API. Their dataset UUID is illustrative.

Every audit includes operation ID/type, column, expanded parameters, reason,
before/after shape, rows affected/removed and removal percentage, cells changed,
columns affected/removed, missing counts, complete before/after dtype maps,
operation details, and structured validation checks.

Counts refer to the input of that step. `cells_changed` counts transformed or
removed cells; conversion counts include nonmissing values processed by an
explicit dtype conversion even if their scalar representation was already numeric.
Row removal counts every removed cell, including missing cells. Missing counts
are column-scoped for column operations and dataset-wide for global operations.
Conversion details distinguish successful conversions, rejected values, and newly
missing values. Imputation records count and finite numeric fill value; categorical
mode labels are omitted. Token standardization records exact recognized tokens.
IQR details include fences and outlier counts. Audits have no timestamps, raw
samples, DataFrames, or filesystem paths. Caller-supplied reasons/tokens are echoed.

## Reproducibility, performance, and limits

The same input and plan produce identical meaningful values and audits. Mode ties
use first appearance, execution order is fixed, and no sampling/randomness is used.
Trimming and deduplication are idempotent. IQR fences are recalculated from each
step's current data, so repeated clipping/removal is not generally idempotent.

Original DataFrames, uploaded bytes, metadata, profiles, and quality results are
preserved. Tests cover both CSV and XLSX upload lifecycles and separate outputs.
Only scalar cells and unique nonblank string headers are supported. Python nested
mutable objects are rejected because a pandas deep copy does not isolate them.

Transforms use pandas masks and vectorized operations. There is an initial deep
copy plus a copy per operation, with additional pandas allocations for removals.
Input scalar checks, validation, dtype maps, and missing counts scan data each step.
Numeric precision checks scan the requested column with Decimal comparisons;
quantiles and duplicate detection have their usual pandas memory/compute costs.
No `iterrows` processing is used. This favors correctness over large-file throughput;
there is no streaming, chunking, background processing, or benchmark guarantee.

Numeric arithmetic/statistics use finite floating point; conversion guards integer
precision loss but does not provide arbitrary-precision decimal arithmetic.
Explicit imputation/clipping may promote a target column to object dtype to keep
unmodified large integers exact. Datetime parsing is limited to the listed formats
and native date/datetime values. Constant-value imputation, infinity clipping,
fuzzy/semantic category normalization, automatic strategy selection, and cleaned
dataset persistence/download are unsupported. No dependencies were added.
