import type { components } from "./api.generated";

export type Dataset = components["schemas"]["DatasetMetadata"];
export type DatasetPreview = components["schemas"]["DatasetPreview"];
export type Dashboard = components["schemas"]["Dashboard"];
export type DashboardWidget = components["schemas"]["DashboardWidget"];
export type DashboardCreate = components["schemas"]["DashboardCreate"];
export type DashboardUpdate = components["schemas"]["DashboardUpdate"];
export type DashboardCollection = components["schemas"]["DashboardCollection"];
export type DashboardLimits = components["schemas"]["DashboardLimits"];
export type Profile = components["schemas"]["DatasetProfile"];
export type SchemaColumn = components["schemas"]["SchemaColumn"];
export type QualityReport = components["schemas"]["DatasetQualityReport"];
export type CleaningPlan = components["schemas"]["CleaningPlan-Output"];
export type CleaningSection = components["schemas"]["CleaningSection"];
export type CleaningExecution =
  components["schemas"]["CleaningExecutionResult"];
export type EDAReport = components["schemas"]["EDAReport"];
export type VisualizationReport = components["schemas"]["VisualizationReport"];
export type Chart = components["schemas"]["ChartSpec"];
export type InsightReport = components["schemas"]["InsightReport"];
export type Insight = components["schemas"]["Insight"];
export type Report = components["schemas"]["Report"];
export type ResourceMap = {
  dataset: Dataset;
  preview: DatasetPreview;
  profile: Profile;
  quality: QualityReport;
  "cleaning-plan": CleaningPlan;
  cleaned: CleaningExecution;
  eda: EDAReport;
  visualizations: VisualizationReport;
  insights: InsightReport;
  report: Report;
};
