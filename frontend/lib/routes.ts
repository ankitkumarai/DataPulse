export const datasetTabs = [
  "overview",
  "profile",
  "quality",
  "cleaning",
  "eda",
  "visualizations",
  "report",
] as const;
export type DatasetTab = (typeof datasetTabs)[number];
