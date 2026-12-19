# Phase 11: Dashboard Builder

**Dashboard = saved presentation configuration. Visualization Engine = source of
truth for charts.** No analytical algorithms, row filters, custom chart definitions,
cleaning execution, or generated code are introduced.

```text
VisualizationReport → existing ChartSpec IDs → Dashboard configuration
                                                     ↓
                               Existing ChartCard / lazy Plotly renderer
```

## Domain and persistence

`backend/app/dashboard/models.py` defines frozen Pydantic v2 models with unknown
fields forbidden. A dashboard stores `dashboard_id`, immutable `dataset_id`,
`name`, `description`, integer `version`, `created_at`, `updated_at`, and widgets.
Each widget stores a bounded `widget_id`, existing `chart_id`, and integer
`x`, `y`, `width`, `height`. Records contain no chart payloads or uploaded data.

`DashboardService` checks dataset existence and validates selected references
against one result from the existing Phase 7 service before each nonempty save.
It never scans unrelated datasets or generates charts independently. Empty saves
and configuration GET/list/delete operations do not request charts. The browser
resolves saved IDs through the existing visualization endpoint and SWR cache.

`DashboardRepository` exposes create/get/list/update/delete. Its current
implementation uses a process-local dictionary and `RLock`, matching the existing
dataset registry. Records survive requests, navigation, and browser reloads while
the API process runs. **They do not survive API restart, development server reload,
or multiple independent workers.** No database or disk persistence is introduced.
The repository stores defensive copies. Deleted datasets make their dashboards
inaccessible through the API; unreachable records are reclaimed at process exit.

## API

| Method | Path | Result |
| --- | --- | --- |
| POST | `/datasets/{dataset_id}/dashboards` | Create; 201 canonical dashboard |
| GET | `/datasets/{dataset_id}/dashboards` | Dataset ID, dashboards, shared layout limits |
| GET | `/datasets/{dataset_id}/dashboards/{dashboard_id}` | Saved configuration |
| PUT | `/datasets/{dataset_id}/dashboards/{dashboard_id}` | Full replacement with required current `version` |
| DELETE | `/datasets/{dataset_id}/dashboards/{dashboard_id}` | Delete configuration only; 204 |
| GET | `/datasets/{dataset_id}/visualizations` | Existing bounded chart library, unchanged |

An empty creation body produces `Untitled dashboard`, an empty description and
no widgets. A populated request has this shape (substitute an actual chart ID):

```json
{
  "name": "Sales overview",
  "description": "Selected generated charts",
  "widgets": [{
    "widget_id": "sales-histogram",
    "chart_id": "<existing chart_id from this dataset>",
    "x": 0, "y": 0, "width": 6, "height": 4
  }]
}
```

Updates use the same structure plus `version`. Creation starts at 1; the repository
atomically compares and increments versions under its lock. Stale updates return
409 without modification. Dataset/dashboard identity cannot be reassigned in the
body. Validation completes before any record is written.

## Layout constraints

| Constraint | Value |
| --- | --- |
| Grid | 12 columns, at most 120 rows |
| Widget width and height | 3–12 columns / 3–12 rows |
| Default size | 6 × 4 |
| Widgets | At most 30 per dashboard |
| Dashboards | At most 100 per dataset |
| Name | 1–100 characters, non-whitespace |
| Description | 0–1,000 characters |
| Widget ID | 1–100 letters, digits, hyphens, underscores |
| Chart ID | 1–100 characters; must resolve in this dataset |
| Create/update JSON body | 64 KiB, checked while streaming |

Coordinates are zero-based integers. Booleans, numeric strings, fractions, negative
positions, overflow beyond grid edges, duplicates, and overlapping rectangles are
rejected. Backend constants define the contract; the list response carries limits
to the frontend. These are fixed domain limits, so `.env.example` needs no new knobs.

Names/descriptions are trimmed on save. Widgets sort by `(y, x, chart_id)`;
random dashboard identity and timestamps do not determine content ordering. New
widgets use deterministic first-fit placement, left to right then top to bottom.
Reordering packs sequential rows while retaining widget dimensions. The server
rejects invalid positions instead of silently moving widgets.

## Frontend workflow

- Dataset navigation adds **Dashboards**, with names, descriptions, chart counts,
  update times, and Open/Edit/Delete actions.
- `/datasets/[datasetId]/dashboards/new` starts a local draft. The chart library
  exposes type, title, description, a lazy preview, and an Add action.
- `/datasets/[datasetId]/dashboards/[dashboardId]` opens view mode; `?edit=1`
  starts editing from the list. View mode has no movement controls.
- Edit mode supports pointer drag/resize with placement preview, earlier/later
  order buttons, numeric Layout controls, removal, name and description editing.
- Layout edits remain local. One explicit Save creates/replaces configuration.
  Pending state disables mutation. Failed saves preserve the draft and offer retry.
  Conflicts offer **Discard draft and load latest**, requiring an explicit click
  before replacing local work.
- Cancel discards local edits. Dirty drafts display an unsaved indicator and use
  the browser unload prompt. Internal navigation has no global route blocker;
  save or cancel before navigating elsewhere.
- Deletion requires a native dialog naming the dashboard, defaults to keeping it,
  and shows success even when deleting the last dashboard. Dataset and analytical
  artifacts are unaffected.

At widths up to 1100px, charts stack in canonical reading order while retaining
desktop coordinates. Pointer handles are hidden there; numeric layout controls
and order buttons remain usable by touch and keyboard. Desktop widgets scroll
internally when too short for all chart evidence.

## Security and performance

All record lookups use `(dataset_id, dashboard_id)` after dataset validation.
Wrong-dataset dashboard access returns 404. Phase 7 chart IDs are opaque hashes
incorporating dataset identity; a foreign reference is indistinguishable from an
unknown reference in the requested chart library. Both return the same safe 404,
without searching other datasets or disclosing whether their charts exist.
A mismatched visualization report itself returns 409. No authentication or user
ownership system is added; dataset scoping is not authentication.

Strict schemas reject arbitrary Plotly definitions, scripts, identity reassignment,
and prototype-like extra fields. React renders metadata as text. Typed errors
conceal exceptions. Streaming body limits apply without Content-Length. Dashboard
responses contain configuration only; existing Phase 7 limits govern chart data.

Selection never refetches/regenerates charts. SWR deduplicates library requests,
and the existing intersection-observed ChartCard lazy-loads Plotly near visible
widgets. The Phase 10 renderer clones specifications before Plotly touches them.
Drag previews stay local and geometry commits on release. One nonempty Save calls
the existing synchronous visualization service once for reference validation.
Missing saved references display an unavailable state instead of fabricated charts.

## Verification and limits

Backend tests cover models, CRUD, canonical ordering, defensive copies, limits,
malformed/chunked requests, isolation, foreign/unknown chart references, stale and
concurrent updates, process lifetime, and CSV/XLSX analytical immutability.
Frontend tests cover contracts, list states, deletion, selection, movement, resize,
overlap, save/cancel/retry/conflicts, safe text and view mode.

The existing isolated Playwright setup covers both Phase 10 workflows and Phase 11
CSV/XLSX dashboard flows at desktop/tablet/mobile sizes. It exercises live Plotly,
desktop pointer gestures, layout controls, reload persistence, version increments,
chart/profile immutability, deletion isolation, browser errors and page overflow.
See [frontend setup and checks](../frontend/README.md) for commands.

Durable storage, multi-worker synchronization, authentication, sharing, custom chart
generation and analytical filters remain outside this phase. Phase 12 now adds
[saved dashboard PDF export](exports.md). Phase 13 adds [Ask DataForge-AI](ask.md)
as a separate dataset workspace; dashboard configuration remains unchanged.
