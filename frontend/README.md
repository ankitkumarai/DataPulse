# DataForge-AI frontend

Phase 10 provides a thin presentation layer for the existing FastAPI analytical pipeline.
Phase 11 adds saved dashboards composed from the existing generated charts.
Phase 12 adds **Export PDF** in saved dashboard view mode, with pending, success,
and retry states. Save or cancel edits before exporting. The backend generates
the PDF from saved configuration and existing artifacts; the browser receives
binary data, bounds its size, and releases the download object URL. No new frontend
dependency is needed. See [export documentation](../docs/exports.md).
Phase 13 adds **Ask DataForge-AI** to dataset navigation. Submit a supported question,
view a scalar/table/existing chart with separate evidence, or refine a clarification.
The page keeps one current answer, bounds question/response sizes, cancels browser
requests on navigation, and provides pending/error/retry states. It uses the generated
OpenAPI contract and runtime validation. No external LLM is required; optional
provider failures preserve validated numerical results. See [Ask documentation](../docs/ask.md).
Next.js App Router, React, TypeScript, Tailwind CSS, SWR, and Plotly render backend
artifacts. No dataset parsing, statistics, scoring, cleaning, or insight generation
occurs in the browser.

## Setup

Tested with Node.js 22.18 and npm 10.9.3 on Windows. From this directory:

```sh
npm ci
cp .env.example .env.local
npm run dev
```

In PowerShell use `npm.cmd` and `Copy-Item .env.example .env.local`. Preserve any
existing environment file. Start the backend separately from the repository root
with `uv run uvicorn backend.app.main:app --reload`. Open http://localhost:3000.

| Setting                    | Example                 | Purpose                                                      |
| -------------------------- | ----------------------- | ------------------------------------------------------------ |
| `NEXT_PUBLIC_API_BASE_URL` | `/api/backend`          | Public browser API prefix; defaults to this relative path    |
| `API_BASE_URL`             | `http://127.0.0.1:8000` | Server-only proxy destination; defaults to the local backend |

The fixed-destination [Next.js rewrite](https://nextjs.org/docs/app/api-reference/config/next-config-js/rewrites)
avoids requiring backend CORS changes. An explicitly configured absolute browser
API URL requires that deployment to support CORS. Set values before a production
`npm run build`, then `npm start`; public values and rewrites are build configuration.
Application code contains no default localhost backend address. Never put provider
keys or credentials in public configuration.

## Routes and presentation

| Route                   | Content                                                          |
| ----------------------- | ---------------------------------------------------------------- |
| `/`                     | Upload entry point, workflow explanation, recent datasets        |
| `/datasets`             | CSV/XLSX upload, metadata search, library, confirmed deletion    |
| `/datasets/[datasetId]` | Overview, server metrics, analysis navigation                    |
| `…/profile`             | Schema, semantic types, missingness, uniqueness, flags           |
| `…/quality`             | Exact backend score, five dimensions, issues, recommendations    |
| `…/cleaning`            | APPLY/REVIEW/ABSTAIN decisions and execution availability        |
| `…/eda`                 | Numeric, categorical, datetime, text, and correlation summaries  |
| `…/visualizations`      | Generated charts, expansion, evidence, sampling and omissions    |
| `…/report`              | Ten report sections, anchor navigation, warnings and limitations |

The validated `[section]` route reuses the dataset layout. Unknown sections return 404. `components/ui.tsx` supplies shared tables, badges, sections, status messages,
evidence disclosures, and empty/error/loading states. Analytical view components
are reused by the complete report. `app/globals.css` defines the common visual
system and responsive layouts.

## Dashboard Builder

Dataset navigation includes Dashboards. `/datasets/[datasetId]/dashboards` lists
saved configurations; `/new` opens the builder and `/[dashboardId]` opens a saved
dashboard. The list's Edit action uses `?edit=1`.

Create dashboard opens a full-screen builder with a chart library on the left and
a canvas on the right. Library cards show chart names, types, and analytical
categories. Hover or focus a card to access its eye preview button; the preview
dialog supports Escape and returns focus to its trigger. Drag cards onto the
canvas or use Add on keyboard/touch devices. Duplicate and unknown chart drops
are ignored or explained, and overlapping drops use the next available space.
Canvas cards show only their editable title and chart. Hover or keyboard focus reveals
move, reorder, delete, and chart-options controls. Each corner has a resize handle.
Chart options include a border color, background color, and up to 12 chart colors,
plus numeric layout controls. Save persists these overrides with the dashboard;
the generated chart data stays unchanged. PDF exports use the saved title and colors.
Desktop pointer drag/resize and
keyboard-accessible numeric Layout controls change local presentation geometry;
earlier/later buttons change reading order. Save explicitly persists the draft.
Cancel discards it. Errors preserve work; version conflicts offer an explicit
discard-and-load-latest action. View mode has no movement controls.

`lib/dashboard-api.ts` extends the existing request client with generated types and
runtime validation; `lib/dashboard-data.ts` shares cached collection/configuration
queries. `lib/dashboard-layout.ts` handles presentation geometry only. Backend
limits arrive with the collection response. `dashboard-list`, `dashboard-workspace`
and `dashboard-canvas` reuse existing UI and lazy ChartCard/Plotly components.

The grid is 12 columns with bounded, non-overlapping widgets. At widths up to
1100px widgets stack in saved reading order. Pointer handles give way to numeric
controls and order buttons. Configuration survives browser reload, but the current
process-local backend repository does not survive API restarts or multiple workers.
See [dashboard API, constraints, security and limitations](../docs/dashboards.md).

## API and cache boundary

`lib/api.ts` centralizes every request: upload, list, metadata, delete, profile,
quality, cleaning-plan, EDA, visualizations, insights, and report. Generated
OpenAPI types in `types/api.generated.ts` are aliased by `types/api.ts`. AJV also
validates responses at runtime against `types/openapi.json`, including nullability;
dataset-specific responses must match the requested UUID. Invalid JSON, invalid
schemas, timeout, network failures, and HTTP 400/404/413/422/500 produce safe,
actionable messages without exposing backend exception text.

Upload uses multipart XHR with actual transfer progress. At 100% it explicitly
waits for server validation; it never invents analytical stage percentages. The
browser checks extension and empty files only. File size and MIME validation stay
with FastAPI. GET timeout is 60 seconds and upload timeout is 120 seconds.

`lib/data.ts` uses SWR's in-memory cache with 60-second request deduplication and
focus throttling, revalidation on mount/focus/reconnection, and manual refresh.
There is no persistent browser cache. The shared layout requests metadata;
individual routes request only their artifact. Overview and report share one
report cache key. Upload/deletion invalidate the list; successful deletion also
clears the dataset's cached resources. Failed requests do not retry endlessly.

Regenerate the contract after intentional backend schema changes:

```sh
# Repository root
uv run python -m scripts.export_frontend_schema
cd frontend
npm run generate:types
npm run typecheck
npm test
```

No frontend cleaning execution method exists. A recommendation is never presented
as completed work. The report renders a supplied execution audit separately, but
the current HTTP backend does not persist previous execution artifacts.

## Charts, accessibility, and safety

Charts use the Phase 7 Plotly specification unchanged. Next.js loads the viewer
client-side, and an intersection observer defers Plotly until a chart approaches
the viewport. Specifications are cloned before Plotly can mutate them. Resize and
unmount cleanup prevent late resize errors. Histogram, box, categorical bar,
scatter, datetime line, and missingness bar are supported. Expand/collapse changes
presentation only. [Plotly configuration](https://plotly.com/javascript/configuration-options/)
disables image export and cloud links. Dashboard authoring selects and arranges
these existing charts; it does not enable downloads or custom chart definitions.

Desktop sidebar navigation becomes mobile navigation. Technical tables scroll
inside labeled regions, charts resize, and report content stacks. Semantic
headings, labeled inputs/buttons, a skip link, visible focus, native confirmation
dialogs, textual severity, chart descriptions, and announced status/error messages
support keyboard and assistive technology use. Tooltips explain schema terms;
full evidence remains available in disclosures.

React renders backend text as text, with no unsafe HTML injection. Dataset UUIDs
are validated before constructing API paths. Filenames never form storage paths.
Deletion requires a dialog naming the dataset and defaults focus to keeping it.
Security headers disable framing and MIME sniffing. This phase adds no secrets,
authentication, or changes to backend ownership/validation behavior.

## Checks

```sh
npm run lint
npm run typecheck
npm test
npm run format:check
npm run build
```

Vitest/Testing Library cover API contracts/errors, upload states, list/deletion,
all analytical views, report composition, and Plotly loading, failure, cleanup,
and late resize rejection. ESLint rejects explicit `any` and warnings.
ESLint 9 and jsdom's transitive `whatwg-encoding` emit upstream installation
deprecations. They were investigated: React accessibility lint plugins currently
require ESLint 9 compatibility; the encoding dependency is test-only. They do not
produce application lint warnings. The lockfile makes installs repeatable.

### Live browser checks

Playwright exercises actual FastAPI CSV and XLSX uploads across desktop 1440×1000,
tablet 834×1112, and mobile 390×844. It visits every dataset page, renders all six
chart types through the XLSX fixture, checks document overflow and browser errors,
captures screenshots, and confirms/cancels deletion. Screenshots are stored in
ignored `test-results/` directories. These checks validate real Plotly rendering
and responsive integration, which jsdom cannot exercise.

The dashboard suite adds six CSV/XLSX flows across the same viewports: select charts,
save, reload, edit, reorder, resize, save again, and confirm deletion. Desktop checks
exercise actual pointer dragging/resizing; every viewport exercises numeric layout
controls. Tests compare server chart/profile artifacts before and after and verify
dashboard deletion preserves the dataset. No external service is required.

Start the isolated synthetic backend from the repository root in terminal 1:

```sh
uv run python -m scripts.serve_frontend_smoke
```

It writes synthetic fixtures into ignored `frontend/.browser-artifacts`, uses
temporary storage under `.pytest_cache`, disables optional narratives, and listens
on port 8020. It does not use the normal dataset store. Stop with Ctrl+C.

In terminal 2, from `frontend`, run the production frontend (PowerShell example):

```powershell
$env:API_BASE_URL = 'http://127.0.0.1:8020'
$env:NEXT_PUBLIC_API_BASE_URL = '/api/backend'
npm.cmd run build
npm.cmd start -- --hostname 127.0.0.1 --port 3020
```

In terminal 3, from `frontend`:

```sh
npx playwright install chromium
npm run test:browser
```

If Chromium is installed, `PLAYWRIGHT_CHROMIUM_EXECUTABLE` may point to its
executable instead. `FRONTEND_TEST_URL` overrides the default port 3020 URL.
Stop both servers afterward; restore normal backend configuration before building
for ordinary use. Tests create and delete only their synthetic datasets.

## Current limits

- Backend analyses are synchronous; a timeout requires retrying or using a smaller
  input. There are no invented processing states or jobs.
- CSV ingestion preserves numeric-looking strings under existing backend semantics;
  eligible XLSX native numbers/dates produce richer charts.
- Analytical API artifacts describe stored originals. The Cleaning page can execute
  server-approved APPLY actions and retain a separate audit and CSV/XLSX downloads.
  Reports still analyze originals unless explicitly supplied a cleaned frame.
  See [cleaned export workflow](../docs/cleaned-dataset-export.md).
- Dataset search filters metadata filenames only, never analytical rows.
- Browser verification covers Chromium; no Safari/Firefox or formal screen-reader
  audit is claimed. Plotly remains a substantial lazy-loaded bundle.
- Dashboards persist only for the running API process, matching dataset metadata.
  Save or cancel drafts before internal navigation; browser unload prompts protect
  dirty drafts, but no global client-route blocker is installed.
- Phases 10–13 (frontend, Dashboard Builder, PDF export, Ask DataForge-AI) are complete.
  Phase 14 adds [offline evaluation](../docs/evaluation/README.md). Ask supports bounded descriptive operations;
  predictions, filters, arbitrary queries, and persistent conversations are absent.
