import type * as Plotly from "plotly.js";
import type { Chart } from "@/types/api";

export type PlotAppearance = {
  colors?: string[] | null;
  background_color?: string | null;
};

export async function loadPlotly() {
  return import("plotly.js-dist-min");
}
export function plotArguments(
  chart: Chart,
  appearance?: PlotAppearance,
): {
  data: Plotly.Data[];
  layout: Partial<Plotly.Layout>;
} {
  const spec: unknown = chart.plotly_spec;
  if (
    !spec ||
    typeof spec !== "object" ||
    !("data" in spec) ||
    !Array.isArray(spec.data) ||
    !("layout" in spec) ||
    !spec.layout ||
    typeof spec.layout !== "object"
  )
    throw new Error("Invalid chart specification");
  const traceTypes: Record<Chart["chart_type"], string> = {
    histogram: "bar",
    box: "box",
    bar: "bar",
    scatter: "scatter",
    line: "scatter",
    missingness_bar: "bar",
    pie: "pie",
    donut: "pie",
    area: "scatter",
    correlation_heatmap: "heatmap",
  };
  if (
    spec.data.length !== 1 ||
    !spec.data[0] ||
    typeof spec.data[0] !== "object" ||
    spec.data[0].type !== traceTypes[chart.chart_type]
  )
    throw new Error("Unsupported chart specification");
  // Plotly mutates its input internally. Clone only the backend's existing specification.
  const result = structuredClone({
    data: spec.data as Plotly.Data[],
    layout: spec.layout as Partial<Plotly.Layout>,
  });
  if (appearance) {
    delete result.layout.title;
    delete result.layout.width;
    delete result.layout.height;
    result.layout.autosize = true;
    result.layout.paper_bgcolor =
      appearance.background_color ?? "rgba(0,0,0,0)";
    result.layout.plot_bgcolor = appearance.background_color ?? "rgba(0,0,0,0)";
    result.layout.margin =
      chart.chart_type === "donut"
        ? { l: 8, r: 8, t: 8, b: 8 }
        : { l: 48, r: 24, t: 16, b: 48 };
    const colors = appearance.colors;
    if (colors?.length) {
      const trace = result.data[0] as Plotly.PlotData;
      result.layout.colorway = colors;
      if (chart.chart_type === "pie" || chart.chart_type === "donut") {
        trace.marker = { ...trace.marker, colors };
      } else if (chart.chart_type === "correlation_heatmap") {
        const scale = colors.length === 1 ? ["#ffffff", colors[0]] : colors;
        trace.colorscale = scale.map((color, index): [number, string] => [
          index / (scale.length - 1),
          color,
        ]);
      } else {
        trace.marker = { ...trace.marker, color: colors[0] };
        trace.line = { ...trace.line, color: colors[0] };
        if (chart.chart_type === "area" || chart.chart_type === "box")
          trace.fillcolor = colors[0];
      }
    }
  }
  return result;
}
