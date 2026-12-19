import type { DashboardLimits, DashboardWidget } from "@/types/api";

// Presentation geometry only. Every persisted constraint is enforced again by the API.
export function layoutError(
  widgets: DashboardWidget[],
  limits: DashboardLimits,
): string | null {
  if (widgets.length > limits.max_widgets!)
    return `Choose at most ${limits.max_widgets} charts.`;
  if (
    new Set(widgets.map((w) => w.widget_id)).size !== widgets.length ||
    new Set(widgets.map((w) => w.chart_id)).size !== widgets.length
  )
    return "Each widget and chart may appear once.";
  for (const [index, w] of widgets.entries()) {
    if (
      ![w.x, w.y, w.width, w.height].every(Number.isFinite) ||
      w.x < 0 ||
      w.y < 0 ||
      w.width < limits.min_width! ||
      w.width > limits.max_width! ||
      w.height < limits.min_height! ||
      w.height > limits.max_height! ||
      w.x + w.width > limits.grid_columns! ||
      w.y + w.height > limits.max_rows!
    )
      return "Widget placement is outside the allowed grid.";
    if (
      widgets
        .slice(index + 1)
        .some(
          (b) =>
            w.x < b.x + b.width &&
            b.x < w.x + w.width &&
            w.y < b.y + b.height &&
            b.y < w.y + w.height,
        )
    )
      return "Widgets cannot overlap. Choose an empty position.";
  }
  return null;
}
export function place(
  widget: DashboardWidget,
  existing: DashboardWidget[],
  limits: DashboardLimits,
): DashboardWidget | null {
  for (let y = 0; y <= limits.max_rows! - widget.height; y++)
    for (let x = 0; x <= limits.grid_columns! - widget.width; x++) {
      const candidate = { ...widget, x, y };
      if (!layoutError([...existing, candidate], limits)) return candidate;
    }
  return null;
}
export function ordered(widgets: DashboardWidget[]) {
  return [...widgets].sort(
    (a, b) => a.y - b.y || a.x - b.x || a.chart_id.localeCompare(b.chart_id),
  );
}
export function reorder(
  widgets: DashboardWidget[],
  id: string,
  direction: -1 | 1,
  limits: DashboardLimits,
): DashboardWidget[] | null {
  const items = ordered(widgets);
  const index = items.findIndex((w) => w.widget_id === id);
  const target = index + direction;
  if (index < 0 || target < 0 || target >= items.length) return widgets;
  [items[index], items[target]] = [items[target], items[index]];
  const result: DashboardWidget[] = [];
  // Sequential rows preserve the requested reading order even with mixed widget sizes.
  let x = 0,
    y = 0,
    rowHeight = 0;
  for (const item of items) {
    if (x + item.width > limits.grid_columns!) {
      x = 0;
      y += rowHeight;
      rowHeight = 0;
    }
    result.push({ ...item, x, y });
    x += item.width;
    rowHeight = Math.max(rowHeight, item.height);
  }
  return layoutError(result, limits) ? null : result;
}
