import type {
  Dashboard,
  DashboardCollection,
  DashboardLimits,
  DashboardWidget,
} from "@/types/api";
import { dataset, report } from "./fixtures";
export const dashboardLimits: DashboardLimits = {
  grid_columns: 12,
  max_rows: 120,
  min_width: 0.5,
  max_width: 12,
  min_height: 0.5,
  max_height: 120,
  max_widgets: 30,
  max_dashboards: 100,
  default_width: 6,
  default_height: 4,
};
export const dashboardWidget: DashboardWidget = {
  widget_id: "first",
  chart_id: report.visualizations!.charts[0].chart_id,
  x: 0,
  y: 0,
  width: 6,
  height: 4,
};
export const dashboard: Dashboard = {
  dashboard_id: "89b9264b-019f-4f38-8c4f-527705937686",
  dataset_id: dataset.dataset_id,
  name: "Sales overview",
  description: "Focused charts",
  version: 1,
  widgets: [dashboardWidget],
  created_at: "2026-09-18T10:00:00Z",
  updated_at: "2026-09-18T10:00:00Z",
};
export const dashboardCollection: DashboardCollection = {
  dataset_id: dataset.dataset_id,
  dashboards: [dashboard],
  limits: dashboardLimits,
};
