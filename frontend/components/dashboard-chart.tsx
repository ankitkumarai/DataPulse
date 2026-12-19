"use client";
import dynamic from "next/dynamic";
import { useMemo } from "react";
import type { Chart, DashboardWidget } from "@/types/api";
import { Loading } from "./ui";

const Plot = dynamic(() => import("./plot"), {
  ssr: false,
  loading: () => <Loading message="Loading chart…" />,
});

export function DashboardChart({
  chart,
  widget,
  editing,
  change,
}: {
  chart: Chart;
  widget: DashboardWidget;
  editing: boolean;
  change: (widget: DashboardWidget) => void;
}) {
  const appearance = useMemo(
    () => ({
      colors: widget.colors,
      background_color: widget.background_color,
    }),
    [widget.colors, widget.background_color],
  );
  return (
    <div className="dashboard-chart-content">
      {editing ? (
        <input
          className="widget-title-input"
          aria-label={`Chart title: ${chart.title}`}
          value={widget.title ?? chart.title}
          maxLength={160}
          onChange={(event) => change({ ...widget, title: event.target.value })}
          onBlur={() => {
            if (!widget.title?.trim()) change({ ...widget, title: null });
          }}
        />
      ) : (
        <h3 className="widget-title">{widget.title ?? chart.title}</h3>
      )}
      <Plot chart={chart} appearance={appearance} />
    </div>
  );
}
