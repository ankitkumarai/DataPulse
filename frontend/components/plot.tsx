"use client";
import { useEffect, useRef, useState } from "react";
import type { Chart } from "@/types/api";
import { loadPlotly, plotArguments, type PlotAppearance } from "@/lib/plotly";
import { Loading } from "./ui";

export default function Plot({
  chart,
  appearance,
}: {
  chart: Chart;
  appearance?: PlotAppearance;
}) {
  const element = useRef<HTMLDivElement>(null);
  const [state, setState] = useState<"loading" | "ready" | "error">("loading");
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    const target = element.current;
    if (!target) return;
    let cancelled = false;
    let cleanup: (() => void) | undefined;
    loadPlotly()
      .then(async (plotly) => {
        if (cancelled) return;
        const { data, layout } = plotArguments(chart, appearance);
        await plotly.newPlot(target, data, layout, {
          responsive: true,
          displaylogo: false,
          modeBarButtonsToRemove: ["toImage", "sendDataToCloud"],
          showLink: false,
          ...(appearance ? { displayModeBar: false } : {}),
        });
        if (cancelled) {
          plotly.purge(target);
          return;
        }
        const observer = new ResizeObserver(() => {
          if (
            cancelled ||
            !target.isConnected ||
            !target.getClientRects().length
          )
            return;
          // Plotly debounces resize. Navigation can remove the graph before it settles.
          void Promise.resolve(plotly.Plots.resize(target)).catch(() => {
            if (
              !cancelled &&
              target.isConnected &&
              target.getClientRects().length
            )
              setState("error");
          });
        });
        observer.observe(target);
        cleanup = () => {
          observer.disconnect();
          plotly.purge(target);
        };
        setState("ready");
      })
      .catch(() => {
        if (!cancelled) setState("error");
      });
    return () => {
      cancelled = true;
      cleanup?.();
    };
  }, [chart, attempt, appearance]);
  return (
    <div className="plot-container">
      <div
        ref={element}
        className="plot"
        data-plot-state={state}
        role="img"
        aria-label={chart.description}
      />
      {state === "loading" && <Loading message="Loading interactive chart…" />}
      {state === "error" && (
        <div className="notice error" role="alert">
          <div>
            <strong>This chart could not be displayed.</strong>
            <p>The analytical evidence is still available in chart details.</p>
            <button
              className="button secondary"
              onClick={() => {
                setState("loading");
                setAttempt((n) => n + 1);
              }}
            >
              Retry chart
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
