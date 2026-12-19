# Cleaned dataset downloads

Open a dataset's **Cleaning** page, review the original quality score and decision
counts, then choose **Clean Dataset**. A synchronous request prepares and validates
both files. After completion, **Download cleaned CSV** and **Download cleaned Excel**
use the dataset-scoped API. Refreshing the page restores the saved audit. The
original file, metadata, profile, reports and other analyses remain original-based.

## Architecture and API

`CleaningDecisionService.plan` reuses profiling and quality assessment.
`CleaningPlan.to_execution_plan()` includes only APPLY actions. The existing
`CleaningService` and Phase 4 `CleaningPipeline` execute those actions on a copy,
with the existing operation postconditions. No second cleaning algorithm exists.
The export coordinator checks audit IDs, counts and column order, serializes both
formats, then atomically publishes files and execution metadata together.

- `GET /datasets/{id}/cleaned`: current plan/content fingerprint and execution
  state: `not_executed`, `completed`, `failed`, or `stale`.
- `POST /datasets/{id}/cleaned`: `CleanedRequest`, containing only
  `{"expected_plan_hash": "<64-character hash from GET>"}`. Extra fields,
  operations, filenames and paths are rejected. Returns `CleaningExecutionResult`.
- `GET /datasets/{id}/cleaned/download?format=csv&execution_id={execution_id}`:
  download CSV; change `format` to `xlsx` for Excel. Both query fields are required.
  Additional query fields are rejected. Downloads do not trigger cleaning.
- The existing `POST /datasets/{id}/clean` remains the Phase 4 explicit-plan API;
  it returns a transient audit and cannot publish or replace these saved exports.

`CleaningExecutionResult` includes dataset/execution identity, source hash,
source kind `original`, plan rule version and full plan/configuration hash,
decision counts, skipped REVIEW/ABSTAIN counts, timestamps, artifact checksums,
sizes, filenames, warnings and the existing `CleaningResult` audit. Actual row,
column and action counts and postconditions are in `result`, not duplicated.
Before completion `result` is absent. A no-op plan succeeds with an explanation.

APPLY is eligibility under existing deterministic policy, not a guarantee that a
domain expert would choose the same change. REVIEW and ABSTAIN are never executed
by this workflow. Rows removed by an approved duplicate action disappear across
all columns, but review/abstain column values on retained rows are not imputed,
clipped or converted. Recommendations and actual execution appear separately.

DataForge-AI automatically applies only cleaning actions that its deterministic
decision engine marks as safe to apply. Actions requiring review or abstention
are not silently changed.

## Identity, lifecycle and storage

SHA-256 identity covers the dataset-scoped complete decision plan, original bytes,
export limits, serializer version and Phase 4 engine version. The execution UUID
is derived from that identity. Phase 5's `plan_version` alone is a policy label,
so it is never used alone as a cache key. Requests for an old fingerprint receive
409. Downloads recompute the current plan and verify identity and artifact hashes;
an incompatible saved plan is never offered as current. Repeated requests for the
same successful result reuse both files and the audit without rerunning Phase 4.

The existing dataset storage owns two additional fixed names: `cleaned.zip` and
temporary `cleaned.tmp` in the UUID upload directory. The internal uncompressed
bundle contains exactly a JSON manifest and the two data files. Atomic replace
publishes all three together, only after serialization succeeds. Incomplete
attempts remove staging files; failed cleaning records contain no downloads.
If storage itself fails, a failure manifest cannot be guaranteed, but success is
not reported. Regeneration invalidates the prior saved bundle before execution.
Only one execution is retained, so repeated calls cannot accumulate versions.

Dataset deletion removes the original and both owned derivative names. Unexpected
files are never recursively removed. A shared dataset lock prevents cleaning and
deletion races within one API process. The dataset registry remains process-local:
files survive a restart but are not automatically rediscovered. This is the
existing local, single-process deployment model; multi-worker coordination,
authentication, registry recovery and automatic orphan cleanup are not added.
UUID scoping is not an authorization boundary; future authentication must apply
the same dataset ownership check to all three endpoints.

## Formats and safety

CSV is deterministic UTF-8 with LF records, CSV quoting, original column order and
names, and no index or metadata columns. Missing values use empty fields. CSV
does not carry types: re-upload retains textual numeric-looking values under the
existing ingestion policy. XLSX contains one visible `Cleaned data` sheet with a
frozen header row, native supported numeric/boolean cells and literal text cells.
No formulas, hyperlinks, external workbook links or macros are created.

**Formula policy:** CSV preserves text exactly, including `=`, `+`, `-`, and `@`
prefixes. Apostrophe-prefixing would change user data, so it is not silently used.
When formula-like text occurs (including headers), the UI warns that spreadsheet
apps may interpret CSV cells as formulas and directs users to Excel. XLSX forces
every text cell, including formulas and error-looking strings, to literal string
type. Open the XLSX download when spreadsheet interpretation is a concern.

Dates/times use ISO text to preserve offsets and precision. Non-finite numbers,
integers of more than 15 digits and floats that Excel's writer cannot represent
exactly are text. Empty strings and missing values both reopen as blank cells in
Excel; CSV uses empty fields for both. These portability limitations are returned
as warnings, not unrecorded cleaning actions. Excel-incompatible control characters
and text longer than 32,767 characters fail the entire export, never truncate.
The CSV checksum is stable for the portable cleaned values. XLSX package timestamps
can change on regeneration; per-file hashes attest bytes and repeated reuse returns
identical bytes. The execution identity remains stable for the same inputs.

Only typed UUID dataset and execution IDs and the CSV/XLSX format enum are accepted.
Client filenames and paths never select files. Storage rejects symlinks/junctions,
downloads verify bounded bundle membership, sizes and SHA-256, and filenames are
ASCII-sanitized. Responses use attachment disposition, exact MIME, `no-store` and
`nosniff`. Errors expose safe codes and messages, not exception text or paths.

## Resource bounds and errors

These defaults are also hard ceilings; environment values may lower them:

| Setting | Default |
| --- | ---: |
| `CLEANED_MAX_ROWS` | 100,000 |
| `CLEANED_MAX_COLUMNS` | 100 |
| `CLEANED_MAX_CELLS` | 1,000,000 |
| `CLEANED_MAX_FILE_SIZE_MB` | 20 per format |

Original bytes remain capped by the upload limit. Row/column/cell bounds are
checked before profiling. The serializer caps aggregate UTF-8 cell text at the
file limit and checks CSV/XLSX byte writes as they occur. Manifest size is capped
at 2 MiB; the internal bundle uses no compression and is bounded by both output
limits plus the manifest. One planning/execution/download request runs per API
process; concurrent requests receive 429 rather than accumulating work. The
frontend caps downloaded bytes at 20 MiB and request waiting at 120 seconds;
navigation aborts browser requests. Aborting or timing out does not cancel a
synchronous server execution; refresh status before retrying.

404 means dataset or completed artifact unavailable; 409 means stale or corrupt
artifact/plan; 413 indicates bounds; 422 indicates invalid request or failed
cleaning/serialization; 429 means busy; storage failures return 500. A missing or
corrupt bundle can be regenerated with a fresh current-plan fingerprint. Existing
ingestion/parser limits still apply before the export workflow begins.

## Verified example

`python -m scripts.generate_cleaned_example` generates
[the actual response](cleaned-export-example.json) using the integration fixture:
101 original rows become 100, one duplicate is removed, and whitespace is trimmed
in 50 city cells. Two APPLY actions execute; one REVIEW and two ABSTAIN items remain
unexecuted. Both downloads reopen and can be re-uploaded and profiled. The original
bytes, metadata, DataFrame and profile are unchanged. Tests cover both CSV and XLSX
inputs and outputs, failure publication, stale plans, reuse, deletion, bounded
serialization and forged/tampered artifact requests.

## Verification (2026-09-30)

- Backend: **869 tests passed**. Coverage: **96.4701%** combined,
  **97.4996%** statements, **92.6087%** branches.
- Ruff, formatting (164 files) and strict mypy (133 source files) passed.
- Frontend: **173 tests passed** across 14 files. ESLint, TypeScript, Prettier
  and the production build passed.
- Browser: **24 workflows passed** across desktop, tablet and mobile: six new
  cleaned-download workflows and 18 existing regression workflows. A further
  mobile run supplied the visually inspected screenshot.
- All four CSV/XLSX upload/download combinations reopened successfully and were
  re-uploaded and profiled. Tests also verify original immutability, safe numeric
  and categorical imputations, decision exclusions, zero-change plans, stale
  protection, deterministic reuse, failed publication, and deletion.
- Temporary browser servers/datasets were removed. The final production build
  uses the normal backend rewrite `http://127.0.0.1:8000`.
