# Phase 12: Dashboard PDF Export

Open a saved dashboard and select **Export PDF**. The button displays pending,
downloaded, and retryable failure states. Export is hidden while editing: save or
cancel first. Only the saved version is downloaded; a stale version returns 409.

## Architecture and API

Saved dashboard → dataset-scoped chart references → completed Phase 7 artifacts →
validated static vector rendering → PDF composition → browser download.

`GET /datasets/{dataset_id}/dashboards/{dashboard_id}/export/pdf`

Optional `expected_version` must be a positive integer. The response is binary
`application/pdf`, with a sanitized `Content-Disposition: attachment` filename,
`Cache-Control: no-store`, `X-Content-Type-Options: nosniff`,
`X-Export-Page-Count`, and `X-Dashboard-Version`. Request bodies are rejected.
Unknown or foreign dashboards return the same scoped 404. Errors contain a safe
code/message; they never return a traceback or renderer diagnostic.

The exporter reads the existing dashboard repository and dataset metadata. It
never loads a DataFrame or invokes profiling, quality, cleaning, EDA, insights,
report composition, or visualization generation. Configuration and analytical
artifacts remain unchanged. No new report summary or analytical values are added.

The pre-existing visualization service previously regenerated each request.
Completed original-dataset responses now also populate a bounded process-local
artifact cache: 32 datasets, 64 MiB total, 8 MiB per report, LRU eviction. Cached
JSON is copied on reads and contains existing chart artifacts, not raw datasets.
Nonempty dashboard saves already validate through that service and populate the
cache. Cache absence returns 409: open Visualizations, then retry. Export itself
never triggers regeneration. Oversized reports remain available through the
unchanged visualization API but cannot be exported through this cache. This
cache and dashboard configurations share the existing process lifetime; restart
recovery and multi-worker shared persistence remain outside this phase.

## Rendering and layout

Runtime dependency **Matplotlib** (locked 3.11.2) supplies chart primitives and
its vector PDF backend, using the existing Python 3.12 environment. One rendering
library handles both drawing and composition, with no browser, Chrome, Kaleido,
network requests, external image files, or frontend export library required.
See the [PDF backend](https://matplotlib.org/stable/api/backend_pdf_api.html) and
[precomputed box rendering](https://matplotlib.org/stable/api/_as_gen/matplotlib.axes.Axes.bxp.html).
Development-only pypdf and pypdfium2 inspect PDF structure/text and rasterize
review previews; they are not used by the application.

The closed adapter accepts only the trace/layout vocabulary emitted by Phase 7:
histogram, box, bar, missingness bar, scatter, and datetime line. Histogram bars
use supplied bins/counts/widths; box plots use supplied five-number summaries.
Scatter and line coordinates are supplied directly. Dates are converted only to
rendering coordinates. No distributions, correlations, aggregations, statistics,
or sampling are calculated. Unsupported traces, extra layout properties, remote
images, nonfinite values, and missing references fail the whole export safely.

A4 portrait pages have 36-point margins and numbered footers. Metadata includes
dashboard name, description, dataset filename/ID, saved version, chart count,
UTC generation time, and export version. Titles, axis labels, descriptions and
existing chart warnings are retained. Each chart stays intact on one page.

Widgets use the Phase 11 canonical order `(y, x, chart_id)`. Adjacent widgets at
the same y coordinate remain side by side when the left widget ends at column 6,
the right starts at column 6 or later, both fit their half, and labels fit.
Other widgets occupy full-width rows. Blank grid gaps are compacted; widget
height controls plot height between 170 and 300 points. Long/many category labels
expand the row and use horizontal bars, preserving the original category order
and values; a caption explicitly discloses this presentation change. Rows that
do not fit move to the next page. This is a deterministic print adaptation,
not an exact screenshot of desktop grid geometry.

Labels wrap rather than becoming tiny. DejaVu Sans is bundled by Matplotlib;
unsupported glyphs display explicit `[U+XXXX]` escapes instead of silent missing
characters. Already truncated Phase 7 labels stay truncated. Panels or metadata
that cannot fit legibly return an actionable readability-limit error. Arbitrary
Plotly annotations/styles are not supported, and interactive hover, zoom, pan,
and filtering are absent. Empty dashboards produce a valid one-page PDF stating
that there are no charts.

## Security and resource limits

- Dataset ownership is checked before resolving chart IDs. Only referenced chart
  artifacts are rendered. Metadata is allowlisted; no filesystem paths, environment
  variables, credentials, raw-data tables, or entire report dumps are included.
  Existing labels and plotted coordinates naturally remain visible in the PDF.
- Dashboard models are revalidated, retaining the Phase 11 maximum of 30 widgets
  and geometry limits. Client-supplied chart specifications are never accepted.
- Text is literal, with TeX/math interpretation disabled. No JavaScript, HTML,
  shell, SQL, remote image fetches, or executable PDF actions are generated.
- Filenames are ASCII alphanumeric/underscore/hyphen slugs up to 64 characters,
  prefixed `dataforge-ai-` and suffixed `.pdf`. Traversal, header injection and reserved
  Windows device names cannot become filesystem targets.
- `EXPORT_MAX_PAGES=32` (1–32), `EXPORT_MAX_FILE_SIZE_MB=20` (1–20), and
  `EXPORT_MAX_SECONDS=60` (1–120) are validated configuration settings. Time checks
  occur between panels/pages and after final PDF serialization; this is a
  cooperative deadline, not a hard interruption of an individual library call.
  The page ceiling allows roughly one page per permitted widget plus metadata;
  the byte ceiling bounds buffered vector output and browser memory, while the
  deadline limits synchronous rendering work for pathological inputs.
- One render runs per process; concurrent requests receive 429 rather than queueing
  unbounded work. Each trace is bounded to 10,000 points or 100 bars, with finite
  numeric magnitude at most 1e150 and bounded label lengths.
- Figures are released per page; an in-memory bounded buffer stores the final PDF.
  There are no production export files or temporary image files to retain/clean.
  The browser bounds streamed downloads to 20 MiB, checks MIME/signature, sanitizes
  attachment names, aborts on navigation, and revokes its download object URL.
- No authentication or cloud-sharing model is introduced. These dataset-scoped
  checks preserve existing isolation; they do not add user authorization.

## Verification

Run the normal backend and frontend checks documented in the READMEs. Export
tests exercise CSV/XLSX downloads, empty/single/paired/multirow/multipage layouts,
all six chart types, deterministic bytes at fixed metadata/time, scope/version
checks, unavailable/invalid charts, cache eviction/copy isolation, resource limits,
safe failures, no analysis calls, and unchanged configuration/source/artifacts.
Frontend tests cover bounded binary handling, filename/error validation, pending
states, duplicate clicks, retry, cancellation, and object-URL cleanup.

Existing Playwright dashboard workflows now download actual PDFs after save and
reload for CSV and XLSX on desktop/tablet/mobile. They verify the attachment,
binary signature, success state and unchanged saved configuration, then continue
through editing and deletion. Browser PDFs are in ignored `frontend/test-results`.

`uv run python -m scripts.generate_export_examples` creates six synthetic PDFs in
ignored `docs/export-previews`: empty, one chart, two charts, multiple rows,
multiple pages, and long labels. The script uses isolated temporary ingestion
storage and cleans it on exit. These files can be opened for visual inspection.
No real datasets or secrets are needed. Phase 13 [Ask DataForge-AI](ask.md) is a
separate dataset interface and does not change the export contract.

### Verification record — 2026-09-19

- Backend: 662 tests passed, 97% overall statement/branch coverage; export service
  and artifact cache each have 100% coverage. Ruff lint/format passed (136 files);
  strict mypy passed (117 source files).
- Frontend: 108 tests passed; ESLint, TypeScript, Prettier and production build
  passed. Generated OpenAPI types refreshed. Normal API proxy restored to port 8000.
- Playwright: all 12 live CSV/XLSX workflows passed across desktop, tablet and
  mobile, including six successful saved-dashboard PDF downloads.
- Visually inspected all six synthetic cases: empty (1 page), one chart (1),
  paired charts (1), multiple rows (2), all chart types across multiple pages (4),
  and long category labels (1). Opened and inspected the actual downloaded CSV
  and XLSX PDFs, confirming titles, metadata, selected charts, readable text,
  intact pagination and no observed clipping/overlap. Downloads were approximately
  28 KiB; synthetic examples ranged from 21 to 49 KiB. These are representative
  examples, not a benchmark for maximum-size dashboards.
- Tests verify saved configuration/version, original files and analytical reports
  remain unchanged. Two pre-existing Starlette/AnyIO deprecation warnings remain
  visible. No failures were suppressed. Isolated test servers were stopped.
