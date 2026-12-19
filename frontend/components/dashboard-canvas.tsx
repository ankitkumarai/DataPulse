"use client";
import {
  useEffect,
  useRef,
  useState,
  type CSSProperties,
  type DragEvent,
  type PointerEvent,
} from "react";
import { MoveDiagonal, MoreHorizontal, Trash2 } from "lucide-react";
import type { Chart, DashboardLimits, DashboardWidget } from "@/types/api";
import { ordered } from "@/lib/dashboard-layout";
import { DashboardChart } from "./dashboard-chart";
import { DashboardWidgetOptions } from "./dashboard-widget-options";
import { Empty } from "./ui";

type Gesture = {
  widget: DashboardWidget;
  mode: "move" | "resize";
  x: number;
  y: number;
  step: number;
  pointer: number;
  corner: "nw" | "ne" | "sw" | "se";
};

export function DashboardCanvas({
  widgets,
  charts,
  limits,
  editing,
  change,
  remove,
  addChart,
}: {
  widgets: DashboardWidget[];
  charts: Chart[];
  limits: DashboardLimits;
  editing: boolean;
  change: (widget: DashboardWidget) => void;
  remove: (id: string) => void;
  addChart?: (chartId: string, position: { x: number; y: number }) => void;
}) {
  const canvas = useRef<HTMLDivElement>(null);
  const [preview, setPreview] = useState<DashboardWidget | null>(null);
  const [dropActive, setDropActive] = useState(false);
  const [optionsId, setOptionsId] = useState<string | null>(null);
  const [menuLeft, setMenuLeft] = useState(0);
  const gesture = useRef<Gesture | null>(null);
  useEffect(() => {
    if (!optionsId) return;
    const dismiss = (event: MouseEvent) => {
      if (
        !(event.target instanceof Element) ||
        !event.target.closest(".widget-menu, .widget-menu-toggle")
      )
        setOptionsId(null);
    };
    document.addEventListener("click", dismiss);
    return () => document.removeEventListener("click", dismiss);
  }, [optionsId]);
  function start(
    event: PointerEvent<HTMLElement>,
    widget: DashboardWidget,
    mode: "move" | "resize",
    corner: "nw" | "ne" | "sw" | "se" = "se",
  ) {
    if (
      event.button !== 0 ||
      !canvas.current ||
      window.matchMedia("(max-width: 1100px)").matches
    )
      return;
    event.preventDefault();
    event.stopPropagation();
    event.currentTarget.setPointerCapture(event.pointerId);
    gesture.current = {
      widget,
      mode,
      corner,
      x: event.clientX,
      y: event.clientY,
      step: (canvas.current.clientWidth - 8) / limits.grid_columns!,
      pointer: event.pointerId,
    };
  }
  function finish(event: PointerEvent<HTMLElement>) {
    const current = gesture.current;
    gesture.current = null;
    setPreview(null);
    if (!current || current.pointer !== event.pointerId) return;
    change(geometry(current, event.clientX, event.clientY));
  }
  function geometry(
    current: Gesture,
    clientX: number,
    clientY: number,
  ): DashboardWidget {
    const { widget, mode, corner } = current;
    const dx = (clientX - current.x) / current.step;
    const dy = (clientY - current.y) / 116;
    const clamp = (n: number, min: number, max: number) =>
      Math.max(min, Math.min(max, Math.round(n * 10000) / 10000));
    if (mode === "move")
      return {
        ...widget,
        x: clamp(widget.x + dx, 0, limits.grid_columns - widget.width),
        y: clamp(widget.y + dy, 0, limits.max_rows - widget.height),
      };
    const west = corner.endsWith("w"),
      north = corner.startsWith("n");
    const right = widget.x + widget.width,
      bottom = widget.y + widget.height;
    const width = clamp(
      widget.width + (west ? -dx : dx),
      limits.min_width,
      Math.min(limits.max_width, west ? right : limits.grid_columns - widget.x),
    );
    const height = clamp(
      widget.height + (north ? -dy : dy),
      limits.min_height,
      Math.min(limits.max_height, north ? bottom : limits.max_rows - widget.y),
    );
    return {
      ...widget,
      width,
      height,
      x: west ? right - width : widget.x,
      y: north ? bottom - height : widget.y,
    };
  }
  function previewMove(event: PointerEvent<HTMLElement>) {
    const current = gesture.current;
    if (current && current.pointer === event.pointerId)
      setPreview(geometry(current, event.clientX, event.clientY));
  }
  function dropChart(event: DragEvent<HTMLDivElement>) {
    event.preventDefault();
    setDropActive(false);
    if (!editing || !addChart || !canvas.current) return;
    const chartId =
      event.dataTransfer.getData("application/x-dataforge-chart") ||
      event.dataTransfer.getData("text/plain");
    if (!charts.some((chart) => chart.chart_id === chartId)) return;
    const bounds = canvas.current.getBoundingClientRect();
    const columnStep = (canvas.current.clientWidth - 8) / limits.grid_columns!;
    const x = Math.max(
      0,
      Math.min(
        limits.grid_columns! - limits.default_width!,
        Math.floor((event.clientX - bounds.left) / columnStep),
      ),
    );
    const y = Math.max(
      0,
      Math.min(
        limits.max_rows! - limits.default_height!,
        Math.floor((event.clientY - bounds.top) / 116),
      ),
    );
    addChart(chartId, { x, y });
  }
  const items = ordered(widgets);
  const position = (widget: DashboardWidget): CSSProperties => ({
    left: `calc(12px + (100% - 8px) * ${widget.x / limits.grid_columns})`,
    top: 12 + widget.y * 116,
    width: `calc((100% - 8px) * ${widget.width / limits.grid_columns} - 16px)`,
    height: widget.height * 116 - 16,
  });
  return (
    <div
      ref={canvas}
      className={`dashboard-canvas ${!items.length ? "is-empty" : ""} ${dropActive ? "is-drop-active" : ""}`}
      aria-label="Dashboard canvas"
      style={
        {
          "--dashboard-columns": limits.grid_columns,
          "--canvas-height": `${Math.max(0, ...widgets.map((w) => (w.y + w.height) * 116 + 12), preview ? (preview.y + preview.height) * 116 + 12 : 0)}px`,
        } as CSSProperties
      }
      onKeyDown={(event) => {
        if (event.key === "Escape") setOptionsId(null);
      }}
      onDragOver={(event) => {
        if (!editing || !addChart) return;
        event.preventDefault();
        event.dataTransfer.dropEffect = "copy";
        setDropActive(true);
      }}
      onDragLeave={(event) => {
        if (!event.currentTarget.contains(event.relatedTarget as Node))
          setDropActive(false);
      }}
      onDrop={dropChart}
    >
      {!items.length && (
        <div className="dashboard-empty-canvas">
          <span className="dashboard-empty-icon" aria-hidden="true">
            +
          </span>
          <Empty
            title={
              editing ? "Drag your charts here" : "This dashboard has no charts"
            }
          >
            {editing
              ? "Choose any chart from the library to start building your dashboard."
              : "Edit this dashboard to add charts from the library."}
          </Empty>
        </div>
      )}
      {preview && (
        <div
          className="layout-ghost"
          aria-hidden="true"
          style={position(preview)}
        >
          Release to apply layout
        </div>
      )}
      {items.map((widget, index) => {
        const chart = charts.find((c) => c.chart_id === widget.chart_id);
        return (
          <section
            key={widget.widget_id}
            onPointerDownCapture={(event) => {
              if (
                !editing ||
                (event.target as Element).closest(
                  "button, input, textarea, select, a, .widget-menu",
                )
              )
                return;
              start(event, widget, "move");
            }}
            onPointerMove={previewMove}
            onPointerUp={finish}
            onPointerCancel={() => {
              gesture.current = null;
              setPreview(null);
            }}

            className={`dashboard-widget compact-widget ${editing ? "is-editable" : ""} ${optionsId === widget.widget_id ? "menu-open" : ""}`}
            aria-label={`Widget ${index + 1}: ${chart?.title ?? "Unavailable chart"}`}
            style={{
              backgroundColor: widget.background_color ?? "transparent",
              borderColor: widget.border_color ?? "transparent",
              ...position(
                preview?.widget_id === widget.widget_id ? preview : widget,
              ),
            }}
          >
            {editing && (
              <button
                type="button"
                className="icon-button widget-menu-toggle"
                aria-label={`Chart options ${index + 1}`}
                aria-expanded={optionsId === widget.widget_id}
                aria-controls={`widget-menu-${widget.widget_id}`}
                onClick={(event) => {
                  const button = event.currentTarget.getBoundingClientRect();
                  const card = event.currentTarget
                    .closest("section")!
                    .getBoundingClientRect();
                  const container = event.currentTarget
                    .closest(".dashboard-fieldset")
                    ?.getBoundingClientRect();
                  const width = Math.min(260, window.innerWidth - 24);
                  const leftEdge = Math.max(12, (container?.left ?? 0) + 8);
                  const rightEdge = Math.min(
                    window.innerWidth - 12,
                    (container?.right ?? window.innerWidth) - 8,
                  );
                  // Let the menu straddle the chart edge, keeping it inside the visible workspace.
                  const left = Math.max(
                    leftEdge,
                    Math.min(
                      button.left + button.width / 2 - 110,
                      rightEdge - width,
                    ),
                  );
                  setMenuLeft(left - card.left);
                  setOptionsId(
                    optionsId === widget.widget_id ? null : widget.widget_id,
                  );
                }}
              >
                <MoreHorizontal size={20} />
              </button>
            )}
            <div className="widget-chart">
              {chart ? (
                <DashboardChart
                  chart={chart}
                  widget={widget}
                  editing={editing}
                  change={change}
                />
              ) : (
                <Empty title="Chart unavailable">
                  This saved reference is no longer in the generated chart
                  library. Edit the dashboard to remove it or retry loading
                  charts.
                </Empty>
              )}
            </div>
            {editing && (
              <ResizeCorners
                index={index + 1}
                onStart={(event, corner) =>
                  start(event, widget, "resize", corner)
                }
                onFinish={finish}
                onMove={previewMove}
                onCancel={() => {
                  gesture.current = null;
                  setPreview(null);
                }}
              />
            )}
            {editing && optionsId === widget.widget_id && (
              <div
                className="widget-menu"
                style={{ left: menuLeft }}
                id={`widget-menu-${widget.widget_id}`}
                role="region"
                aria-label="Chart actions"
              >
                <DashboardWidgetOptions
                  deleteAction={
                    <button
                      type="button"
                      className="widget-delete-button"
                      aria-label={`Remove widget ${index + 1}`}
                      onClick={() => remove(widget.widget_id)}
                    >
                      <Trash2 size={13} /> Delete
                    </button>
                  }
                  widget={widget}
                  limits={limits}
                  change={change}
                  close={() => setOptionsId(null)}
                />
              </div>
            )}
          </section>
        );
      })}
    </div>
  );
}

function ResizeCorners({
  index,
  onStart,
  onFinish,
  onMove,
  onCancel,
}: {
  index: number;
  onStart: (
    event: PointerEvent<HTMLElement>,
    corner: Gesture["corner"],
  ) => void;
  onFinish: (event: PointerEvent<HTMLElement>) => void;
  onMove: (event: PointerEvent<HTMLElement>) => void;
  onCancel: () => void;
}) {
  return (["nw", "ne", "sw", "se"] as const).map((corner) => (
    <button
      key={corner}
      type="button"
      className={`icon-button resize-handle pointer-handle corner-${corner}`}
      aria-label={
        corner === "se"
          ? `Resize widget ${index}`
          : `Resize widget ${index} ${corner}`
      }
      title="Drag to resize this corner"
      onPointerDown={(event) => onStart(event, corner)}
      onPointerUp={onFinish}
      onPointerMove={onMove}
      onPointerCancel={onCancel}
    >
      <MoveDiagonal size={19} />
    </button>
  ));
}
