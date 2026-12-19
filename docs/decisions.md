# Phase 5: Cleaning Decision Engine

Phase 4 executes transformations. Phase 5 decides/recommends transformations.
Planning is read-only. [Phase 6 EDA](eda.md) is a separate read-only analytical engine.

`GET /datasets/{dataset_id}/cleaning-plan` returns a version `1.0` decision plan:
`actions` contains APPLY items, `review_items` contains REVIEW items, and
`abstentions` contains ABSTAIN items. APPLY means eligible for a caller's explicit
execution, not already applied or domain-certified. REVIEW requires a human to
confirm the operation and parameters. ABSTAIN explicitly declines a transformation.

Every item has an action ID, rule ID, supported operation (or null for informational
items), target column, parameters, state, deterministic reason, evidence, contextual
quality issue IDs, and priority. Evidence consists of source (`profile`, `quality`,
or `policy`), metric, finite scalar value, and optional threshold. It contains no
raw row/category values. Confidence is expressed through decision state and
evidence, not an invented probability. The plan includes source rule versions
and a deterministic summary. See the complete [CSV example](decision-example.json)
and [XLSX example](decision-xlsx-example.json), generated against the running API.

## Version 1.0 policy

These fixed thresholds are engineering defaults, not guarantees that a change is
appropriate for every business dataset. No request-time rule tuning is exposed.

| Evidence | Decision and suggested operation |
| --- | --- |
| Zero exact duplicate rows | No duplicate item. |
| More than 0%, strictly below 5% duplicates | APPLY `remove_duplicates`, `keep=first`, using Phase 3 count/percentage. Repetitions may still be intentional. |
| At least 5% duplicates, including at least 20% | REVIEW duplicate removal because substantial row loss could occur. |
| Potential identifier, identifier semantic type, identifier name signal, or UUID signal | ABSTAIN from all column transformations, including drops, fills, trims, conversions, and clipping. Name protection applies even with low coverage, constants, or all-null values. |
| All-null non-identifier column | REVIEW `drop_all_null_columns` targeting exactly that column; separately ABSTAIN from imputation because neither mode nor median exists. |
| Constant non-identifier column | REVIEW `drop_constant_columns` targeting exactly that column; no other column operation is proposed until schema intent is clarified. |
| Unknown semantic type | ABSTAIN from automatic semantic transformation. |
| High cardinality alone | Informational ABSTAIN; no encoding, bucketing, or dropping. Other independently evidenced problems may still be considered. |
| Numeric missingness >0%, <5%, at least 20 observed values | APPLY `impute_numeric`, `strategy=median`, only with available finite median, no unrepresentable values, no infinity, and no earlier APPLY deduplication. |
| Categorical missingness >0%, <5%, at least 20 observed values | APPLY `impute_categorical`, `strategy=mode`, only with explicitly established unique mode and no earlier APPLY deduplication. |
| Missingness at least 5%, below 50% | REVIEW imputation for eligible numeric/categorical columns; 20–50% remains REVIEW. |
| Missingness at least 50% | ABSTAIN from imputation; do not automatically drop the column. All-null/constant protections take precedence. |
| Insufficient observations or tied/unavailable mode evidence | REVIEW; no automatic invented value. |
| Unavailable median or unsafe numeric representation | ABSTAIN from automatic numeric imputation. |
| Free text, boolean, or datetime missingness | ABSTAIN; semantics are domain-dependent. No automatic `Unknown` category. |
| Measured outer whitespace in eligible text/categorical columns | APPLY `normalize_whitespace`; no case, punctuation, internal-space, or semantic changes. Unknown evidence produces no trim proposal. |
| Phase 3 potential category fragmentation | ABSTAIN from semantic normalization; advise review without inventing mappings. Explicit outer trim can still be independently eligible. |
| Numeric-like strings | REVIEW `convert_numeric_like`, `errors=raise`; numeric appearance does not establish measurement semantics. |
| Datetime candidate | REVIEW `convert_datetime`; initial parameters are `errors=raise`, `format=%Y-%m-%d`, `utc=false`. Reviewer must choose the exact supported format/timezone before execution. No automatic date conversion. |
| Native analytical numeric +inf/-inf | APPLY `handle_infinity`, `policy=replace_with_nan`; record both counts and require reassessment of newly missing values. Identifier/constant/unknown protections take precedence. |
| Assessed IQR outliers | REVIEW `clip_outliers`, `allow_identifier=false`, regardless of prevalence. No automatic clipping or outlier row removal. Recheck fences after earlier changes and handle infinity first. |
| Absolute skewness at least 1 | Informational ABSTAIN; this threshold only controls the notice. Skewness never causes a cleaning operation, log transform, scaling, or clipping. |
| No rows or no columns | No APPLY items; explicit empty-data abstention and summary. |

Mixed/invalid numeric or date strings do not gain a conversion proposal unless the
existing profiler identifies a candidate. They may have other independently
measured issues. Native datetime columns require no dtype conversion.
Missing-token standardization is not inferred: no profile evidence establishes
that a label such as `NA` or `Unknown` is actually missing. Phase 4 still supports
explicit caller-requested standardization.

## Ordering and conflict handling

Priorities are numeric and fixed: safety 0, duplicates 10, infinity 20, missingness
30, whitespace 40, schema/type review 50, category review 60, outlier review 70,
information 80. Within priority, items sort by column name then action ID.
Each group is sorted; consumers displaying all groups together use the same key.
Column IDs are `rule:SHA256(full-column-name)`; dataset IDs use `rule:dataset`.
No timestamps, random IDs, external calls, or unstable issue ordering are used.

Hard identifier protection ends column rule evaluation. All-null schema review
and undefined-imputation abstention are compatible: neither authorizes a fill or
drop. Constant schema review suppresses additional column transformations.
Statistical imputation is demoted to REVIEW when APPLY duplicate removal changes
frequencies. Infinity removal may be APPLY, but existing missingness is separately
REVIEW/ABSTAIN; the engine does not infer a new fill threshold from future nulls.
Without these conflicts, eligible imputation precedes trimming, preserving the
frequency evidence used for mode selection. No step silently approves a review.

## Service and explicit execution compatibility

The service obtains one profile from the existing profiling service, passes that
same model to `QualityService.assess_profile`, and evaluates both models. No second
registry, filesystem access in routes/rules, or independent DataFrame scans exist.
The engine rejects mismatched dataset/profile versions, inconsistent shape counts,
and disagreements about duplicate measurements with the existing safe profile
error convention. HTTP errors remain 404 for missing datasets and 422 for malformed
UUIDs or unsupported profile data. No exception paths or stack traces are exposed.

```python
from backend.app.decision.engine import CleaningDecisionEngine

decision_plan = CleaningDecisionEngine().evaluate(profile, quality_report)
execution_plan = decision_plan.to_execution_plan()
# This creates a Phase 4 specification; it does not execute it.
```

The decision `CleaningPlan` is distinct from the Phase 4 `CleaningPlan`.
`to_execution_plan()` exports APPLY items only and validates against the existing
Phase 4 contract, including its maximum 100-operation limit. Large plans need
explicit caller review/batching; export never truncates. The existing
`POST /datasets/{id}/clean` behavior is unchanged and still requires explicit
operation specifications. No execution is triggered by generating/exporting plans.

## Measurements and performance

The only profile additions are nullable evidence fields:
`outer_whitespace_count` performs one string inspection pass per column during
profiling; `mode_is_unique` reuses the existing complete category frequency list.
The latter does not depend on displayed top-N labels or truncation. Older payloads
missing these fields default to unknown, disabling automatic trim/mode decisions.
No original values, types, or profiling/quality heuristics were changed.

Decision work scales with profile columns and quality items plus sorting and model
validation. It creates no DataFrame copies, recomputes no quantiles/modes/dates,
and accesses no raw files. Each HTTP request profiles afresh as before; there is
no cache, persisted plan, snapshot fingerprint, or background worker. The internal
engine expects profile and quality from the same snapshot; matching UUID/version
alone cannot detect every externally supplied stale report. Replan after mutation.

## Safety and verification

Tests cover threshold edges (including exactly 5% and 50%), mode ties hidden by
top-N, all-null/constant/identifier precedence, insufficient data, dtype ambiguity,
non-finite/precision evidence, whitespace, skewness, IQR review, operation ordering,
JSON safety, and compatibility of exported APPLY operations with Phase 4.
Snapshots verify profile, quality, DataFrame, metadata, and original bytes remain
unchanged. API tests prohibit calls to the executor and count exactly one loader,
profiler, and quality assessment per request. CSV/XLSX live checks verify repeated
identical plans and unchanged uploaded files. No dependencies were added.

Intentionally unsupported: automatic semantic mappings, dtype coercion, outlier
removal, identifier synthesis, free-text fills, threshold configuration, LLMs,
automatic plan execution, persisted plans, and EDA. Numeric/date reviews are
suggestions, not promises that their initial parameters will succeed on every
value. Phase 4 revalidates any explicitly requested execution against actual data.
