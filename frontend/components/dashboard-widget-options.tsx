"use client";
import type { ReactNode } from "react";
import { X } from "lucide-react";
import type { DashboardLimits, DashboardWidget } from "@/types/api";

export function DashboardWidgetOptions({
  widget,
  limits,
  change,
  close,
  deleteAction,
}: {
  widget: DashboardWidget;
  limits: DashboardLimits;
  change: (widget: DashboardWidget) => void;
  close: () => void;
  deleteAction?: ReactNode;
}) {
  const colors = widget.colors?.length
    ? widget.colors
    : ["#207eb1", "#ff7f0e", "#167b66"];
  return (
    <div className="widget-options-inline">
      <div className="chart-preview-heading">
        <h2 id="widget-options-title">Chart options</h2>
        {deleteAction}
        <button
          type="button"
          className="icon-button"
          aria-label="Close chart options"
          onClick={close}
        >
          <X size={16} />
        </button>
      </div>
      <div className="widget-appearance-controls">
        <div className="widget-color-option">
          <label>
            <input
              type="checkbox"
              checked={!!widget.border_color}
              onChange={(event) =>
                change({
                  ...widget,
                  border_color: event.target.checked ? "#c39412" : null,
                })
              }
            />{" "}
            Add border
          </label>
          {widget.border_color && (
            <input
              aria-label="Border color"
              type="color"
              value={widget.border_color}
              onChange={(event) =>
                change({ ...widget, border_color: event.target.value })
              }
            />
          )}
        </div>
        <div className="widget-color-option">
          <label>
            <input
              type="checkbox"
              checked={!!widget.background_color}
              onChange={(event) =>
                change({
                  ...widget,
                  background_color: event.target.checked ? "#f1f7f3" : null,
                })
              }
            />{" "}
            Add background
          </label>
          {widget.background_color && (
            <input
              aria-label="Background color"
              type="color"
              value={widget.background_color}
              onChange={(event) =>
                change({ ...widget, background_color: event.target.value })
              }
            />
          )}
        </div>
        <fieldset className="widget-palette">
          <legend>Chart colors</legend>
          {colors.map((color, index) => (
            <input
              key={index}
              aria-label={`Chart color ${index + 1}`}
              type="color"
              value={color}
              onChange={(event) =>
                change({
                  ...widget,
                  colors: colors.map((value, i) =>
                    i === index ? event.target.value : value,
                  ),
                })
              }
            />
          ))}
          <button
            type="button"
            className="button secondary"
            disabled={colors.length >= 12}
            onClick={() =>
              change({ ...widget, colors: [...colors, "#9563bb"] })
            }
          >
            Add color
          </button>
        </fieldset>
        <button
          type="button"
          className="text-button"
          onClick={() =>
            change({
              ...widget,
              border_color: null,
              background_color: null,
              colors: [],
            })
          }
        >
          Reset appearance
        </button>
      </div>
      <details className="widget-layout">
        <summary>Size and position</summary>
        <form
          key={`${widget.x}-${widget.y}-${widget.width}-${widget.height}`}
          onSubmit={(event) => {
            event.preventDefault();
            const values = new FormData(event.currentTarget);
            change({
              ...widget,
              x: Number(values.get("x")),
              y: Number(values.get("y")),
              width: Number(values.get("width")),
              height: Number(values.get("height")),
            });
          }}
        >
          {(
            [
              [
                "x",
                "Column (zero-based)",
                0,
                limits.grid_columns - limits.min_width,
              ],
              ["y", "Row (zero-based)", 0, limits.max_rows - limits.min_height],
              ["width", "Width", limits.min_width, limits.max_width],
              ["height", "Height", limits.min_height, limits.max_height],
            ] as const
          ).map(([key, label, min, max]) => (
            <label key={key}>
              {label}
              <input
                name={key}
                type="number"
                required
                step="any"
                min={min}
                max={max}
                defaultValue={widget[key]}
              />
            </label>
          ))}
          <button className="button secondary" type="submit">
            Apply layout
          </button>
        </form>
      </details>
    </div>
  );
}
