import type { AskResult } from "@/lib/ask-api";
import { dataset } from "./fixtures";
export const answer: AskResult = {
  dataset_id: dataset.dataset_id,
  question: "Average revenue",
  status: "success",
  answer_type: "scalar",
  summary: "The requested descriptive result is shown with its evidence.",
  intent: { operation: "aggregate", column: "revenue", aggregation: "mean" },
  values: { value: 58.55, valid_observations: 20 },
  table: null,
  chart: null,
  evidence: [
    {
      source: "profile",
      dataset_id: dataset.dataset_id,
      columns: ["revenue"],
      operation: "aggregate",
      description: "Finite numeric observations from the stored original.",
      valid_observations: 20,
      artifact_version: "phase2-v1",
    },
  ],
  warnings: [],
  clarification_options: [],
  error_code: null,
  execution_metadata: {
    source: "original",
    parser: "deterministic",
    provider_status: "disabled",
    narrative_status: "not_requested",
    truncated: false,
    ask_version: "phase13-v1",
  },
};
