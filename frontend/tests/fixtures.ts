import reportJson from "../../docs/report-example.json";
import profileJson from "../../docs/profile-example.json";
import { validateResponse } from "@/lib/api";
import type { Dataset, DatasetPreview } from "@/types/api";
export const report = validateResponse("report", reportJson);
export const profile = validateResponse("profile", profileJson);
export const dataset: Dataset = {
  dataset_id: report.dataset_id,
  original_filename: "analysis.xlsx",
  file_extension: ".xlsx",
  file_size_bytes: 1024,
  row_count: report.dataset.row_count,
  column_count: report.dataset.column_count,
  columns: report.schema_profile.columns.map((column) => column.column_name),
  created_at: "2026-09-18T10:00:00Z",
  selected_sheet: "Sheet1",
};

export const preview: DatasetPreview = {
  dataset_id: dataset.dataset_id,
  columns: ["customer", "score", "active", "note"],
  rows: [
    ["Asha", 92.5, true, "Ready"],
    ["Ben", 81, false, null],
    ["Chen", 74, true, ""],
    ["Divya", 88, true, "Review"],
    ["Eli", 69, false, "Follow up"],
  ],
  displayed_row_count: 5,
  total_row_count: dataset.row_count,
  truncated_cell_count: 0,
};
