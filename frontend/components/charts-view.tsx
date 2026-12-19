"use client";
import dynamic from "next/dynamic";
import { useEffect, useRef, useState } from "react";
import { Download, Maximize2, Minimize2 } from "lucide-react";
import type { Chart, VisualizationReport } from "@/types/api";
import { label } from "@/lib/format";
import { downloadPdf, exportVisualizationsPdf } from "@/lib/export-api";
import { Badge, Empty, ErrorState, Evidence, Loading } from "./ui";

const Plot = dynamic(() => import("./plot"), {
  ssr: false,
  loading: () => <Loading message="Loading chart viewer…" />,
});

function VisualizationsDownload({ datasetId }: { datasetId: string }) {
  const [busy, setBusy] = useState(false);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const active = useRef<AbortController | null>(null);
  useEffect(() => () => active.current?.abort(), []);

  async function start() {
    if (active.current) return;
    const controller = new AbortController();
    active.current = controller;
    setBusy(true);
    setSaved(false);
    setError(null);
    try {
      const file = await exportVisualizationsPdf(datasetId, controller.signal);
      if (!controller.signal.aborted) {
        downloadPdf(file);
        setSaved(true);
      }
    } catch (failure) {
      if (!controller.signal.aborted) setError(failure);
    } finally {
      active.current = null;
      if (!controller.signal.aborted) setBusy(false);
    }
  }

  return (
    <div className="visualization-download">
      <button
        className="button secondary"
        disabled={busy}
        aria-busy={busy}
        onClick={() => void start()}
      >
        <Download size={16} aria-hidden="true" />
        {busy ? "Creating PDF…" : "Download Visuals"}
      </button>
      {busy && (
        <span className="small muted" role="status">
          Adding all generated charts to the PDF…
        </span>
      )}
      {saved && (
        <span className="small" role="status">
          Visuals PDF downloaded.
        </span>
      )}
      {error != null && <ErrorState error={error} retry={() => void start()} />}
    </div>
  );
}

export function ChartCard({
  chart,
  expandable = true,
  idPrefix = "chart",
}: {
  chart: Chart;
  expandable?: boolean;
  idPrefix?: string;
}) {
  const [expanded, setExpanded] = useState(false);
  const [visible, setVisible] = useState(false);
  const card = useRef<HTMLElement>(null);
  useEffect(() => {
    const observer = new IntersectionObserver(
      (entries) => {
        if (entries.some((entry) => entry.isIntersecting)) {
          setVisible(true);
          observer.disconnect();
        }
      },
      { rootMargin: "250px" },
    );
    if (card.current) observer.observe(card.current);
    return () => observer.disconnect();
  }, []);
  return (
    <article
      ref={card}
      id={`${idPrefix}-${chart.chart_id}`}
      className={`chart-card ${expanded ? "expanded" : ""}`}
    >
      <div className="chart-heading">
        <div>
          <Badge>{label(chart.chart_type)}</Badge>
          {chart.intent && <Badge>{label(chart.intent)}</Badge>}
          <h3>{chart.title}</h3>
        </div>
        {expandable && (
          <button
            className="icon-button"
            aria-label={expanded ? "Collapse chart" : "Expand chart"}
            aria-pressed={expanded}
            onClick={() => setExpanded(!expanded)}
          >
            {expanded ? <Minimize2 size={18} /> : <Maximize2 size={18} />}
          </button>
        )}
      </div>
      {visible ? (
        <Plot chart={chart} />
      ) : (
        <div className="chart-placeholder">
          Chart loads as you explore this section.
        </div>
      )}
      <p className="muted">{chart.description}</p>
      {chart.warnings.map((warning) => (
        <p className="small notice" key={warning}>
          {warning}
        </p>
      ))}
      <Evidence
        title="Why this chart · evidence and sampling"
        value={{
          reason: chart.reason,
          evidence: chart.evidence,
          sampling: chart.sampling,
          aggregation: chart.aggregation,
          data_columns: chart.data_columns,
        }}
      />
    </article>
  );
}
export function ChartsView({
  visualizations,
}: {
  visualizations: VisualizationReport;
}) {
  const [intent, setIntent] = useState("all");
  const intents = [
    ...new Set(
      visualizations.charts.flatMap((chart) =>
        chart.intent ? [chart.intent] : [],
      ),
    ),
  ].sort();
  const visibleCharts = visualizations.charts.filter(
    (chart) => intent === "all" || chart.intent === intent,
  );
  return (
    <>
      <div className="visualization-toolbar">
        <p className="section-intro">{visualizations.summary}</p>
        {visualizations.charts.length > 0 && visualizations.dataset_id && (
          <VisualizationsDownload datasetId={visualizations.dataset_id} />
        )}
      </div>
      {intents.length > 1 && (
        <label>
          Analytical perspective{" "}
          <select
            value={intent}
            onChange={(event) => setIntent(event.target.value)}
          >
            <option value="all">
              All perspectives ({visualizations.charts.length})
            </option>
            {intents.map((value) => (
              <option key={value} value={value}>
                {label(value)}
              </option>
            ))}
          </select>
        </label>
      )}
      {visualizations.charts.length ? (
        <div className="chart-grid">
          {visibleCharts.map((chart) => (
            <ChartCard chart={chart} key={chart.chart_id} />
          ))}
        </div>
      ) : (
        <Empty title="No charts generated">
          No chart candidates met the configured eligibility rules and limits.
          See omissions for details.
        </Empty>
      )}
      <Evidence
        title={`Omitted charts (${visualizations.omitted_chart_count}) and configuration`}
        value={{
          omitted_charts: visualizations.omitted_charts,
          omitted_details_truncated: visualizations.omitted_details_truncated,
          configuration: visualizations.configuration,
        }}
      />
    </>
  );
}
