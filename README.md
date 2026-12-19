# DataForge-AI

## Overview

DataForge-AI will be an AI-powered data analysis platform for CSV and Excel
datasets, emphasizing reproducible processing, explainable transformations,
auditability, and data safety.

## Planned capabilities

- Dataset ingestion, profiling, and data-quality detection.
- Missing-value handling, duplicate detection, inconsistency checks, outlier
  analysis, and context-aware preprocessing.
- Automated EDA, visualizations, analytical insights, and complete reports.
- Interactive dashboards, custom charts, and PDF dashboard exports.
- A controlled natural-language “Ask DataForge-AI” interface.

## Current implementation status

**Phase 14 - Evaluation & Benchmarking**

Implemented: the Phase 0 foundation plus validated CSV/XLSX uploads, immutable
original-file storage, ingestion metadata, dataset retrieval/deletion, and a
service interface for loading pandas DataFrames. Phase 2 adds deterministic,
read-only dataset profiles, semantic type inference, descriptive statistics, and
raw quality indicators. Phase 3 interprets those profiles as structured quality
issues, investigation recommendations, and transparent heuristic scores.
**Assessment remains read-only.** Phase 4 executes explicitly supplied cleaning
plans on separate DataFrames, with ordered audits and postcondition validation.
`POST /datasets/{dataset_id}/clean` returns metadata and audit records; the internal
service returns the separate cleaned DataFrame. Cleaned outputs are not persisted.
See [cleaning operations, parameters, and examples](docs/cleaning.md).
Phase 5 generates deterministic, evidence-backed APPLY, REVIEW, and ABSTAIN decisions
from the existing profile and quality report. `GET /datasets/{dataset_id}/cleaning-plan`
is read-only and never executes operations. See [decision rules and thresholds](docs/decisions.md).
Phase 6 adds read-only analytical summaries, distributions, quantiles, bounded
Pearson correlations, and deterministic findings. `GET /datasets/{dataset_id}/eda`
analyzes the stored original and labels its source; internal EDA accepts separate
cleaned outputs. See [EDA behavior, limits, and examples](docs/eda.md).
Phase 7 adds deterministic, bounded Plotly chart specifications through
`GET /datasets/{dataset_id}/visualizations`. It consumes EDA, protects identifiers,
and explains selections, omissions, and sampling. The route labels its stored
original source; internal callers can supply cleaned output and matching EDA.
See [visualization rules, configuration, and examples](docs/visualizations.md).
Phase 8 adds `GET /datasets/{dataset_id}/insights`: bounded, deterministic insights
grounded in profile, quality, and EDA evidence, with optional references to existing
charts supplied internally. An optional constrained narrative provider can select
validated wording; unavailable or invalid output falls back to deterministic text.
See [insight rules, limits, privacy, and examples](docs/insights.md).
Phase 9 adds `GET /datasets/{dataset_id}/report`, composing the existing profile,
quality, cleaning decisions, EDA, charts, and insights into a structured JSON report.
The pure composer also accepts existing cleaning audits and transient cleaned artifacts.
Content IDs are deterministic; generation timestamps are separate. No cleaning is
executed by report generation. See [report sections, reuse, and examples](docs/reports.md).
Phase 10 adds a responsive Next.js workspace for uploads, dataset management,
profiles, quality, cleaning recommendations, EDA, Plotly visualizations, insights,
and complete HTML reports. It presents backend artifacts without recalculating
analytical results. See [frontend setup, routes, and tests](frontend/README.md).
Phase 11 adds dataset-scoped dashboards: select existing charts, arrange/resize
widgets, save, reopen, edit, and delete with version conflict protection.
Configuration uses process-local persistence matching the dataset registry;
it survives page reloads but not API restarts. See [dashboard documentation](docs/dashboards.md).
Phase 12 adds browser-free PDF downloads of saved dashboards, using existing chart
artifacts without rerunning analysis. See [export architecture, limits, and checks](docs/exports.md).
Phase 13 adds Ask DataForge-AI: supported natural-language questions map to a closed
DSL and deterministic, read-only answers with evidence. It works locally without
an LLM; optional providers can only parse validated intents or select approved
narration. See [Ask DataForge-AI operations, privacy, and limits](docs/ask.md).
Phase 14 adds an offline synthetic evaluation suite, independent ground-truth
checks, structured results, deterministic replay and measured performance baselines.
See [evaluation commands and methodology](docs/evaluation/README.md).
Phase 15 Production Hardening remains deferred.
There is no database, authentication, bundled external LLM
provider, background processing, or deployment infrastructure.

Ask also supports subgroup rates, comparisons of group averages and rates,
differences between outcome-group averages, tied event counts, numeric threshold
filters, and two-column breakdowns. For example: ?What is the purchase rate among
School-educated customers??, ?Are women more likely to purchase than men??, or
?Among customers older than 60, how many purchased??. Results are calculated from
the selected dataset, not preset example answers. Rates include their matching
count and denominator; missing or unrecognized outcomes are excluded and noted.
These comparisons describe the uploaded data, not predictions or causal effects.


## Running the frontend

Run the existing FastAPI server on port 8000 in one terminal. In another terminal,
with Node.js 22.18 or newer installed:

```sh
cd frontend
npm ci
cp .env.example .env.local
npm run dev
```

On Windows PowerShell, use `npm.cmd` and `Copy-Item .env.example .env.local`.
Open http://localhost:3000. The example configuration proxies `/api/backend` to
the local API; configure `API_BASE_URL` before starting or building for another
backend. Preserve any existing `.env.local`. No backend secrets belong in
frontend environment files. Production usage is `npm run build` then `npm start`.

## Technology stack

Python 3.12, uv, FastAPI, Uvicorn, Pydantic v2, pydantic-settings, pandas,
openpyxl, and python-multipart. NumPy is installed as a pandas dependency.
Development tools: pytest, pytest-cov, HTTPX (endpoint tests), Ruff, mypy,
pandas-stubs, and types-openpyxl.
Direct dependency ranges live in `pyproject.toml`; `uv.lock` records exact resolutions.

## Project structure

```text
DataForge-AI/
├── backend/
│   ├── app/
│   │   ├── api/health.py
│   │   ├── api/datasets.py
│   │   ├── core/config.py
│   │   ├── core/logging.py
│   │   ├── ingestion/         # Models, validation, loaders, registry, and service
│   │   ├── profiling/         # Read-only inference, statistics, and orchestration
│   │   ├── quality/           # Profile-based rules, scoring, reports, and service
│   │   ├── __main__.py
│   │   └── main.py
│   └── tests/
├── frontend/README.md
├── data/README.md
├── docs/architecture.md
├── .python-version
├── .env.example
├── .gitignore
├── pyproject.toml
├── uv.lock
└── README.md
```

## Local development setup

Install [uv](https://docs.astral.sh/uv/getting-started/installation/), then run all
commands from the repository root:

```sh
uv python install 3.12
uv sync --locked
```

uv creates `.venv` and installs development dependencies by default. Activation is
unnecessary when using `uv run`. Optionally copy `.env.example` to `.env` and edit
local values (PowerShell: `Copy-Item .env.example .env`; POSIX: `cp .env.example .env`).
Never commit `.env` or secrets. The example is safe and contains no credentials.

Environment variables override the root `.env` file. Defaults are development
values: `APP_NAME=DataForge-AI`, `APP_ENV=development`, `DEBUG=false`,
`API_HOST=127.0.0.1`, `API_PORT=8000`, `MAX_UPLOAD_SIZE_MB=25`,
`ALLOWED_FILE_EXTENSIONS=[".csv", ".xlsx"]`, `DATA_DIR=data`, and `PROFILE_TOP_N=5`.
`PROFILE_TOP_N` limits category frequency entries per column (1–20).
Lists use JSON array syntax; the allowed extensions must be a non-empty subset
of `.csv` and `.xlsx`. Relative data directories resolve against the project
root, not the shell's working directory. Size limits use MiB (1024 × 1024 bytes).

In a restricted workspace, uv can use local cache and Python directories. Set
these before the setup commands in PowerShell if needed:

```powershell
$env:UV_CACHE_DIR = "$PWD/.uv-cache"
$env:UV_PYTHON_INSTALL_DIR = "$PWD/.uv-python"
```

## Running the backend

```sh
uv run python -m backend.app
```

This entry point honors `API_HOST` and `API_PORT`. For automatic development reload:

```sh
uv run uvicorn backend.app.main:app --reload --host 127.0.0.1 --port 8000
```

The direct Uvicorn command uses its CLI host/port flags. At the default address,
open `http://127.0.0.1:8000/docs` for API documentation.
`GET http://127.0.0.1:8000/health` returns HTTP 200 and `{"status":"ok"}`.
This is a process health check; no external services are involved.

Use one application process/worker: registry contents are not shared between
processes. Reloading or restarting the server clears the registry.

## Dataset API

| Endpoint | Behavior |
| --- | --- |
| `POST /datasets/upload` | Multipart `file` field; returns metadata with HTTP 201 |
| `GET /datasets` | Lists registered dataset metadata |
| `GET /datasets/{dataset_id}` | Returns metadata; HTTP 404 for unknown UUIDs |
| `GET /datasets/{dataset_id}/profile` | Computes a structured read-only profile |
| `GET /datasets/{dataset_id}/quality` | Assesses five quality dimensions from a profile |
| `DELETE /datasets/{dataset_id}` | Removes original and registration; HTTP 204 |
| `GET /health` | Returns `{"status":"ok"}` |

Example (use `curl.exe` instead of `curl` in Windows PowerShell):

```sh
curl -F "file=@sales.csv" http://127.0.0.1:8000/datasets/upload
curl http://127.0.0.1:8000/datasets
curl http://127.0.0.1:8000/datasets/DATASET_UUID
curl http://127.0.0.1:8000/datasets/DATASET_UUID/profile
curl http://127.0.0.1:8000/datasets/DATASET_UUID/quality
curl -X DELETE http://127.0.0.1:8000/datasets/DATASET_UUID
```

You can also upload from the `/docs` page. Metadata includes UUID, original
filename, extension, byte size, row/column counts, column names, UTC creation
time, and `selected_sheet` (`null` for CSV). Responses never include a DataFrame,
data rows, or internal storage paths.

### Supported formats and validation

- CSV: comma-separated UTF-8, optionally with a BOM; first record is the header.
  Standard quoted fields and embedded newlines are supported. Values remain
  strings, including leading zeros, empty strings, and literal `NA`/`NULL`.
  Blank data records are retained as all-empty rows. Unequal record widths,
  malformed quoting, and invalid UTF-8 are rejected; no rows are silently skipped.
- XLSX: openpyxl reads worksheets in workbook order, selecting the first with
  at least one non-empty cell. Its first row is the header. Validation failure
  on that sheet rejects the workbook instead of silently selecting another.
  Completely blank worksheets are skipped. The selected sheet is recorded.
  Native cell values/types, empty cells, and formula expressions are retained;
  formulas are not executed and sheets are not combined.
- Header names must be non-blank text and unique exactly as supplied. Names are
  never stripped, normalized, or renamed. Numeric Excel headers are rejected.
- Empty files, zero-column datasets, empty workbooks, and headers-only datasets
  are rejected. A data row containing only blank cells still counts as a row.
- `.xls` and other formats are explicitly unsupported. MIME declarations alone
  do not determine validity; the selected loader must successfully parse the file.

Ingestion errors have the form
`{"detail":{"code":"malformed_csv","message":"..."}}`.
Unsupported formats return 415, oversize files 413, structural/parsing errors 422,
unknown dataset UUIDs 404, and storage failures 500. FastAPI retains its standard
422 validation response for missing upload fields and malformed UUID parameters.
Errors omit parser diagnostics, raw contents, and internal paths.

### Storage and registry

**Phase 1 uses local filesystem storage and an in-memory dataset registry.
Persistence will be introduced in a later phase.**

Original bytes are stored at `DATA_DIR/uploads/{generated_uuid}/original.csv`
or `original.xlsx`, using exclusive creation. The supplied filename is metadata
only and never determines the filesystem path. Repeated filenames produce
different UUIDs. Size enforcement uses bounded reads before parsing; failed
uploads are removed where storage permissions permit. Originals are not rewritten.

The registry is **development-only** and **non-persistent**. Restarting leaves
files on disk but clears discoverable metadata. This phase does not scan or
re-register orphaned files. Deletion only targets a registered UUID's controlled
original path; it rejects redirected paths and never recursively deletes folders.
If an original is already missing, deletion can still remove its registration.

### Current limitations

- No authentication or persistent database; intended for trusted local development.
- No background workers, large-scale ingestion, streaming analysis, or global
  registry across multiple workers. The in-process service serializes file operations.
- Multipart parsing may spool files to temporary disk before the service enforces
  its limit. The limit bounds source bytes, not decompressed XLSX size or DataFrame
  memory. Network/proxy quotas and decompression/memory budgets are future work.
- CSV uses the standard-library parser's field-size limit (normally 131072
  characters); oversized fields receive a controlled parsing error.
- Excel uses the worksheet's stored cell rectangle, which may include styled blank
  cells. Cell types follow openpyxl decoding; formatting, charts, merged-cell layout,
  and other workbook objects are not represented in the DataFrame. All original
  workbook bytes remain intact on disk.
- Storage cleanup failures are logged without source data; leftovers may need
  local maintenance. Filesystem permissions must restrict storage to the app user;
  this is not protection against a hostile process racing filesystem operations.

The ingestion service exposes `get(dataset_id)` and `load_dataframe(dataset_id)`
for later phases, keeping upload mechanics and loader details out of analysis code.

## Dataset profiler

`GET /datasets/{dataset_id}/profile` loads through the existing ingestion service
and returns dimensions, deep DataFrame memory usage, dtype/semantic classifications,
missingness, cardinality, duplicates, and column-specific statistics. It also lists
constant, high-cardinality, and potential identifier columns and counts infinities.
The profile contains no overall quality score, raw rows, or free-text samples.
Categorical summaries include a bounded number of labels and counts.

Semantic types are `numeric`, `categorical`, `boolean`, `datetime`,
`datetime_candidate`, `text`, `identifier`, and `unknown`. Rules use native value
types, exact cardinality, safe boolean/ISO-date patterns, and conservative identifier
evidence. Each column exposes its inference reason and identifier signals.
**Semantic classification is heuristic, not perfect ground truth.**

CSV ingestion preserves strings: numeric-looking values get `numeric_like=true`
without numeric coercion/statistics, and empty strings or literal `NA`/`NULL` are
not pandas nulls. XLSX native numeric cells receive numeric statistics even though
the ingestion DataFrame uses object dtype. No source values are changed.

Missing percentages use total rows per column and total cells for the dataset.
Unique counts exclude nulls, with percentages over non-null rows. Duplicate rows
count repetitions after the first occurrence. Numeric statistics use finite values
only, sample standard deviation, linear quartiles, and adjusted sample skewness.
Undefined or unrepresentable results are JSON `null`; infinity counts are separate.

Calculations are exact over all rows (no sampling) and deterministic for the same
data, options, and dependency versions. Profiles are recomputed, not persisted.
Numerical statistics use floating-point arithmetic, with its normal precision limits.
See [profiling rules, metrics, and limitations](docs/profiling.md) and the
[complete synthetic example response](docs/profile-example.json).

## Data quality assessment

`GET /datasets/{dataset_id}/quality` calls the existing profiler once and evaluates
completeness, uniqueness, validity, consistency, and outlier health. The response
contains component scores, configured/effective weights, evidence counts, coverage,
stable issue IDs, severity, recommendations, and a deterministic summary.

| Dimension | Weight | Scored evidence |
| --- | --- | --- |
| Completeness | 30% | Missing cells / total cells |
| Uniqueness | 20% | Repeated full rows / total rows |
| Validity | 20% | Infinite native numbers / assessed non-null native numbers |
| Consistency | 15% | Potential non-dominant case/whitespace variants / observed category occurrences |
| Outlier health | 15% | IQR outlier cells / eligible finite numeric cells |

Each score is `100 × (1 − affected_count / evaluated_count)`, rounded to two decimals.
The overall score is the weighted average of assessed component scores. A dimension
without evidence has `score=null`, `status=not_assessed`, and effective weight zero;
remaining weights are renormalized. Empty/zero-column datasets have no overall score.
The report exposes coverage so a high partial score is not mistaken for full validation.

Status bands are excellent (≥90), good (≥75), needs_attention (≥60), poor (≥40), and
critical (<40). **These scores, weights, and thresholds are engineering heuristics,
not a scientifically validated or universal statistical standard.** An aggregate
score never replaces reviewing individual critical issues.

Missingness becomes warning at 20% and critical at 50%; duplicates at 5% and 20%.
Infinity issues are warning below 5% and critical at ≥5% of a column's non-null
values. Potential IQR outliers are informational below 1% and warning at ≥1%,
including ≥5%; they may be legitimate observations. Identifiers, high cardinality,
constants, numeric-like text, and ambiguous types receive contextual recommendations
without automatic score penalties. Consistency is limited to available untruncated,
unambiguous top-category labels, not a full vocabulary audit.

Exact IQR counts are a small additive profiler extension, computed by a vectorized
comparison of the existing temporary numeric array. No second file load or separate
data-processing pipeline is introduced. Zero-IQR columns, small samples, unavailable
fences, identifiers, and non-numeric semantic roles are not outlier-scored.

See [quality rules and scoring methodology](docs/quality.md) and the
[complete synthetic quality response](docs/quality-example.json). CSV numeric strings
still remain text; blank strings still do not count as pandas nulls. No cleaning,
category merging, imputation, type conversion, or outlier treatment occurs.

## Running tests

```sh
uv run pytest
uv run pytest --cov
```

Tests use FastAPI's TestClient and require no external server. Configuration tests
are isolated from local `.env` files and application environment variables.

If a sandbox blocks pytest's system temporary directory, select a workspace-local
temporary root before running tests (PowerShell):

```powershell
New-Item -ItemType Directory -Force .pytest_cache | Out-Null
$env:PYTEST_DEBUG_TEMPROOT = "$PWD/.pytest_cache"
```

The locked test stack currently emits two upstream deprecation warnings about
Starlette's HTTPX support and AnyIO's `BlockingPortal` alias. Tests pass; warnings
remain visible so they can be addressed when updating the testing dependencies.

## Running linting

```sh
uv run ruff check .
uv run ruff format --check .
```

Use `uv run ruff format .` to apply formatting.

## Running type checks

```sh
uv run mypy backend
```

## Roadmap

- Phase 0: project foundation (complete).
- Phase 1: dataset ingestion (complete).
- Phase 2: dataset profiling and schema intelligence (complete).
- Phase 3: data quality assessment (complete).
- Phase 4: explicit, auditable data cleaning (complete).
- Phase 5: deterministic cleaning decisions (complete).
- Phase 6: automated exploratory analysis (complete).
- Phase 7: bounded visualization specifications (complete).
- Phase 8: evidence-grounded AI insight engine (complete).
- Phase 9: structured analytical report composition (complete).
- Phase 10: frontend presentation layer (complete).
- Phase 11: Dashboard Builder (complete).
- Phase 12: saved dashboard PDF export (complete).
- Phase 13: Ask DataForge-AI (complete).
- Phase 14: Evaluation & Benchmarking (complete).

See [architecture and security principles](docs/architecture.md) for boundaries
and requirements for future work.
# Visualization intelligence enhancement

The existing visualization engine now selects complementary analytical intents
before rendering. It supports pie/donut composition, grouped comparisons,
calendar-year trends, cumulative areas, and correlation heatmaps alongside the
original charts. Defaults cap output at 20 charts and retain at most 100 metadata
candidates. Strict numeric/ISO-text plotting projections leave uploaded values,
profile types, quality scores, and cleaning decisions unchanged.

See [selection rules, limits, compatibility, and limitations](docs/visualization-intelligence.md),
[actual example mappings](docs/visualization-intelligence-examples.json), and the
[version 1.1 evaluation report](docs/evaluation/reports/v1.1.md).

## Cleaned dataset downloads

Open a dataset's **Cleaning** page and choose **Clean Dataset** to execute only
the existing decision engine's APPLY actions. Validation and separate CSV/Excel
downloads preserve the original. REVIEW and ABSTAIN actions stay unexecuted.
See [workflow, API, security, limits and retention](docs/cleaned-dataset-export.md)
and [an actual execution result](docs/cleaned-export-example.json).



