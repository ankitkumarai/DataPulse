"use client";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { useSWRConfig } from "swr";
import { ArrowLeft, Eye, GripVertical, X } from "lucide-react";
import type {
  Dashboard,
  DashboardCreate,
  DashboardLimits,
  DashboardWidget,
  VisualizationReport,
} from "@/types/api";
import { useResource } from "@/lib/data";
import { api, ApiError } from "@/lib/api";
import { snapshotDashboard } from "@/lib/dashboard-snapshot";
import { dashboardApi } from "@/lib/dashboard-api";
import {
  dashboardKey,
  dashboardsKey,
  useDashboard,
  useDashboards,
} from "@/lib/dashboard-data";
import { layoutError, ordered, place } from "@/lib/dashboard-layout";
import { label } from "@/lib/format";
import { Badge, Empty, ErrorState, Loading, PageTitle } from "./ui";
import { ChartCard } from "./charts-view";
import { DashboardCanvas } from "./dashboard-canvas";
import { DashboardExport } from "./dashboard-export";

type Draft = Required<DashboardCreate>;
const draftFrom = (dashboard?: Dashboard): Draft => ({
  name: dashboard?.name ?? "Untitled dashboard",
  description: dashboard?.description ?? "",
  widgets: dashboard?.widgets ?? [],
});

export function DashboardEditor({
  datasetId,
  initial,
  limits,
  visualizations,
  initiallyEditing = false,
}: {
  datasetId: string;
  initial?: Dashboard;
  limits: DashboardLimits;
  visualizations: VisualizationReport;
  initiallyEditing?: boolean;
}) {
  const router = useRouter();
  const { mutate } = useSWRConfig();
  const base = `/datasets/${datasetId}/dashboards`;
  const [saved, setSaved] = useState(initial);
  const [draft, setDraft] = useState<Draft>(() => draftFrom(initial));
  const [editing, setEditing] = useState(!initial || initiallyEditing);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [feedback, setFeedback] = useState("");
  const [success, setSuccess] = useState("");
  const [preview, setPreview] = useState<string | null>(null);
  const stage = useRef<HTMLDivElement>(null);
  const previewDialog = useRef<HTMLDialogElement>(null);
  const dirty = JSON.stringify(draft) !== JSON.stringify(draftFrom(saved));
  useEffect(() => {
    if (!editing || !dirty) return;
    const warn = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = "";
    };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [editing, dirty]);
  useEffect(() => {
    if (!preview) return;
    const dialog = previewDialog.current;
    dialog?.showModal();
    return () => dialog?.close();
  }, [preview]);
  useEffect(() => {
    if (!editing) return;
    const previous = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => {
      document.body.style.overflow = previous;
    };
  }, [editing]);
  function widgetsChanged(widgets: DashboardWidget[]) {
    const issue = layoutError(widgets, limits);
    if (issue) {
      setFeedback(issue);
      return;
    }
    setDraft((previous) => ({ ...previous, widgets: ordered(widgets) }));
    setFeedback("");
    setSuccess("");
  }
  function add(chartId: string, position?: { x: number; y: number }) {
    if (
      busy ||
      !editing ||
      !visualizations.charts.some((chart) => chart.chart_id === chartId)
    )
      return;
    if (draft.widgets.some((widget) => widget.chart_id === chartId)) {
      setFeedback("That chart is already on the dashboard.");
      return;
    }
    if (draft.widgets.length >= limits.max_widgets!) {
      setFeedback(`Choose at most ${limits.max_widgets} charts.`);
      return;
    }
    const candidate = {
      widget_id: `widget-${chartId.split(":").at(-1)}`,
      chart_id: chartId,
      x: position?.x ?? 0,
      y: position?.y ?? 0,
      width: limits.default_width!,
      height: limits.default_height!,
    };
    const preferred = position
      ? !layoutError([...draft.widgets, candidate], limits)
        ? candidate
        : null
      : null;
    const widget = preferred ?? place(candidate, draft.widgets, limits);
    if (widget) widgetsChanged([...draft.widgets, widget]);
    else
      setFeedback("No space remains in the grid. Remove or resize a widget.");
  }
  async function save() {
    const issue = layoutError(draft.widgets, limits);
    if (
      !draft.name.trim() ||
      draft.name.length > 100 ||
      draft.description.length > 1000 ||
      issue
    ) {
      setFeedback(
        issue ??
          "Enter a dashboard name (up to 100 characters) and a description of at most 1,000 characters.",
      );
      return;
    }
    setBusy(true);
    setError(null);
    setFeedback("");
    try {
      const result = saved
        ? await dashboardApi.update(datasetId, saved.dashboard_id, {
            ...draft,
            version: saved.version,
          })
        : await dashboardApi.create(datasetId, draft);
      setSaved(result);
      setDraft(draftFrom(result));
      setEditing(false);
      setSuccess("Dashboard saved.");
      await mutate(dashboardKey(datasetId, result.dashboard_id), result, {
        revalidate: false,
      });
      void mutate(dashboardsKey(datasetId));
      if (!saved) router.replace(`${base}/${result.dashboard_id}`);
    } catch (failure) {
      setError(failure);
    } finally {
      setBusy(false);
    }
  }
  async function loadLatest() {
    if (!saved) return;
    setBusy(true);
    try {
      const latest = await dashboardApi.get(datasetId, saved.dashboard_id);
      setSaved(latest);
      setDraft(draftFrom(latest));
      setError(null);
      setFeedback("");
      setSuccess(
        "Latest saved version loaded. Your previous draft was discarded.",
      );
      await mutate(dashboardKey(datasetId, latest.dashboard_id), latest, {
        revalidate: false,
      });
    } catch (failure) {
      setError(failure);
    } finally {
      setBusy(false);
    }
  }
  function cancel() {
    setDraft(draftFrom(saved));
    setEditing(false);
    setError(null);
    setFeedback("");
    setPreview(null);
    if (!saved) router.push(base);
    else router.replace(`${base}/${saved.dashboard_id}`);
  }
  const previewChart = visualizations.charts.find(
    (chart) => chart.chart_id === preview,
  );
  return (
    <div
      className={`dashboard-editor-shell ${editing ? "is-fullscreen" : ""}`}
      aria-label={editing ? "Dashboard builder" : undefined}
    >
      {!editing && (
        <Link className="back-link" href={base}>
          ← All dashboards
        </Link>
      )}
      <PageTitle
        eyebrow={editing ? undefined : "SAVED DASHBOARD"}
        title={editing ? "Shape your view" : (saved?.name ?? draft.name)}
        description={
          editing
            ? "Select generated charts, arrange your canvas, then save your configuration."
            : saved?.description || "A focused view of your generated charts."
        }
        action={
          <div className="dashboard-actions">
            {editing ? (
              <>
                <button
                  type="button"
                  className="button secondary"
                  disabled={busy}
                  onClick={() => router.push(base)}
                >
                  <ArrowLeft size={16} aria-hidden="true" /> Back
                </button>
                <button
                  className="button secondary"
                  disabled={busy}
                  onClick={cancel}
                >
                  Cancel changes
                </button>
                <button
                  className="button primary"
                  disabled={busy}
                  onClick={() => void save()}
                >
                  {busy ? "Saving…" : "Save dashboard"}
                </button>
              </>
            ) : (
              <>
                {saved && (
                  <DashboardExport
                    key={`${saved.dashboard_id}:${saved.version}`}
                    datasetId={datasetId}
                    dashboardId={saved.dashboard_id}
                    version={saved.version}
                    capture={async (signal) => {
                      const latest = await dashboardApi.get(
                        datasetId,
                        saved.dashboard_id,
                      );
                      if (latest.version !== saved.version)
                        throw new ApiError(
                          409,
                          "This dashboard changed. Reload it before exporting.",
                        );
                      const canvas =
                        stage.current?.querySelector<HTMLElement>(
                          ".dashboard-canvas",
                        );
                      if (!canvas)
                        throw new ApiError(
                          409,
                          "Open the dashboard before exporting.",
                        );
                      const dataset = await api.get(datasetId, "dataset");
                      return snapshotDashboard(
                        canvas,
                        saved.name,
                        saved.description,
                        signal,
                        {
                          datasetName: dataset.original_filename,
                          version: saved.version,
                        },
                      );
                    }}
                  />
                )}
                <button
                  className="button primary"
                  onClick={() => {
                    setEditing(true);
                    setSuccess("");
                  }}
                >
                  Edit dashboard
                </button>
              </>
            )}
          </div>
        }
      />
      {success && (
        <p className="notice success" role="status">
          {success}
        </p>
      )}
      {error != null && (
        <ErrorState
          error={error}
          retry={busy ? undefined : () => void save()}
        />
      )}
      {error instanceof ApiError && error.status === 409 && (
        <button
          className="button secondary"
          disabled={busy}
          onClick={() => void loadLatest()}
        >
          Discard draft and load latest
        </button>
      )}
      {feedback && (
        <p className="notice error" role="alert">
          {feedback}
        </p>
      )}
      <div className={`dashboard-builder ${editing ? "is-editing" : ""}`}>
        {editing && (
          <aside className="chart-library" aria-label="Available charts">
            <div className="chart-library-heading">
              <div>
                <h2>Available charts</h2>
              </div>
              <span className="chart-count">
                {visualizations.charts.length}
              </span>
            </div>
            <p className="small muted chart-library-help">
              Drag a chart onto the canvas. Use the eye to preview it first.
            </p>
            {visualizations.charts.length ? (
              visualizations.charts.map((chart) => {
                const selected = draft.widgets.some(
                  (w) => w.chart_id === chart.chart_id,
                );
                return (
                  <article key={chart.chart_id} className="library-item">
                    <div
                      className={`library-item-drag ${selected ? "is-selected" : ""}`}
                      draggable={!selected && !busy}
                      aria-label={`Drag ${chart.title} to dashboard`}
                      onDragStart={(event) => {
                        event.dataTransfer.effectAllowed = "copy";
                        event.dataTransfer.setData(
                          "application/x-dataforge-chart",
                          chart.chart_id,
                        );
                        event.dataTransfer.setData(
                          "text/plain",
                          chart.chart_id,
                        );
                      }}
                    >
                      <GripVertical size={17} aria-hidden="true" />
                      <div className="library-item-copy">
                        <h3>{chart.title}</h3>
                        <div className="library-item-badges">
                          <Badge>{label(chart.chart_type)}</Badge>
                          <Badge>{label(chart.intent ?? "analysis")}</Badge>
                        </div>
                      </div>
                    </div>
                    <div className="library-item-actions">
                      <button
                        className="library-add-button"
                        disabled={selected || busy}
                        onClick={() => add(chart.chart_id)}
                        aria-label={`Add ${chart.title}`}
                      >
                        {selected ? "Added" : "Add"}
                      </button>
                      <button
                        className="library-preview-button"
                        aria-label={`Preview ${chart.title}`}
                        title="Preview chart"
                        onClick={() => setPreview(chart.chart_id)}
                      >
                        <Eye size={18} aria-hidden="true" />
                      </button>
                    </div>
                  </article>
                );
              })
            ) : (
              <Empty title="No charts available">
                No visualization charts are available for this dataset. Existing
                eligibility rules determine what can be shown.
              </Empty>
            )}
          </aside>
        )}
        <div className="dashboard-stage" ref={stage}>
          <div className="dashboard-stage-heading">
            {editing ? (
              <div className="dashboard-canvas-title">
                <input
                  aria-label="Dashboard name"
                  className="dashboard-title-input"
                  placeholder="Dashboard title"
                  value={draft.name}
                  maxLength={100}
                  required
                  disabled={busy}
                  onChange={(event) =>
                    setDraft({ ...draft, name: event.target.value })
                  }
                />
                <textarea
                  aria-label="Description"
                  className="dashboard-description-input"
                  placeholder="Add a description"
                  value={draft.description}
                  maxLength={1000}
                  rows={2}
                  disabled={busy}
                  onChange={(event) =>
                    setDraft({ ...draft, description: event.target.value })
                  }
                />
              </div>
            ) : (
              <h2>Dashboard charts</h2>
            )}
          </div>
          <fieldset disabled={busy} className="dashboard-fieldset">
            <legend className="sr-only">Dashboard widgets</legend>
            <DashboardCanvas
              widgets={draft.widgets}
              charts={visualizations.charts}
              limits={limits}
              editing={editing}
              change={(widget) =>
                widgetsChanged(
                  draft.widgets.map((w) =>
                    w.widget_id === widget.widget_id ? widget : w,
                  ),
                )
              }
              remove={(id) =>
                widgetsChanged(draft.widgets.filter((w) => w.widget_id !== id))
              }
              addChart={
                editing && !busy
                  ? (chartId, position) => add(chartId, position)
                  : undefined
              }
            />
          </fieldset>
          <p className="small muted dashboard-note">
            On smaller screens, charts stack in saved reading order. Desktop
            positions remain unchanged.
          </p>
        </div>
      </div>
      {previewChart && (
        <dialog
          ref={previewDialog}
          className="chart-preview-dialog"
          aria-labelledby="chart-preview-title"
          onCancel={(event) => {
            event.preventDefault();
            setPreview(null);
          }}
        >
          <div className="chart-preview-heading">
            <div>
              <p className="eyebrow">CHART PREVIEW</p>
              <h2 id="chart-preview-title">{previewChart.title}</h2>
            </div>
            <button
              type="button"
              className="icon-button"
              aria-label="Close chart preview"
              onClick={() => setPreview(null)}
            >
              <X size={20} aria-hidden="true" />
            </button>
          </div>
          <ChartCard
            chart={previewChart}
            expandable={false}
            idPrefix="preview-chart"
          />
        </dialog>
      )}
    </div>
  );
}

export function DashboardWorkspace({
  datasetId,
  dashboardId,
  initiallyEditing = false,
}: {
  datasetId: string;
  dashboardId: string;
  initiallyEditing?: boolean;
}) {
  const collection = useDashboards(datasetId);
  const dashboard = useDashboard(datasetId, dashboardId);
  const charts = useResource(datasetId, "visualizations");
  const failure = collection.error ?? dashboard.error ?? charts.error;
  const unavailable =
    !collection.data ||
    !charts.data ||
    (dashboardId !== "new" && !dashboard.data);
  if (failure && unavailable)
    return (
      <ErrorState
        error={failure}
        retry={() => {
          void collection.mutate();
          void dashboard.mutate();
          void charts.mutate();
        }}
      />
    );
  if (
    !collection.data ||
    !charts.data ||
    (dashboardId !== "new" && !dashboard.data)
  )
    return <Loading message="Opening dashboard and generated chart library…" />;
  // Drafts remain local during revalidation. A stale version is rejected on explicit save.
  return (
    <>
      {failure && (
        <p className="notice error" role="alert">
          Results could not be refreshed. Your open draft is preserved; saving
          will check the latest version.
        </p>
      )}
      <DashboardEditor
        key={dashboardId}
        datasetId={datasetId}
        initial={dashboard.data}
        limits={collection.data.limits}
        visualizations={charts.data}
        initiallyEditing={initiallyEditing}
      />
    </>
  );
}
