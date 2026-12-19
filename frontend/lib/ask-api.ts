import Ajv from "ajv/dist/2020";
import addFormats from "ajv-formats";
import schema from "@/types/openapi.json";
import type { components } from "@/types/api.generated";
import { apiBase, ApiError, datasetPath } from "./api";

export type AskResult = components["schemas"]["AskResult"];
const ajv = new Ajv({ strict: false });
addFormats(ajv);
ajv.addSchema({
  $id: "ask",
  $defs: JSON.parse(
    JSON.stringify(schema.components.schemas).replaceAll(
      "#/components/schemas/",
      "#/$defs/",
    ),
  ),
});

export function validateAnswer(value: unknown, datasetId: string): AskResult {
  if (!ajv.getSchema("ask#/$defs/AskResult")?.(value))
    throw new ApiError(
      502,
      "The answer could not be read. Check server compatibility and retry.",
    );
  const answer = value as AskResult;
  if (
    answer.dataset_id !== datasetId ||
    answer.evidence.some((item) => item.dataset_id !== datasetId) ||
    (answer.status === "success" &&
      (!answer.intent || !answer.evidence.length)) ||
    (answer.answer_type === "chart" && !answer.chart) ||
    (answer.answer_type === "table" && !answer.table) ||
    answer.table?.rows.some(
      (row) => row.length !== answer.table!.columns.length,
    )
  )
    throw new ApiError(
      502,
      "The answer did not match this dataset or its evidence. Please retry.",
    );
  return answer;
}

export async function askDataset(
  datasetId: string,
  question: string,
  signal?: AbortSignal,
): Promise<AskResult> {
  const path = `${datasetPath(datasetId)}/ask`;
  if (!question.trim() || question.length > 1000)
    throw new ApiError(422, "Enter a question of 1 to 1,000 characters.");
  const controller = new AbortController();
  const cancel = () => controller.abort();
  signal?.addEventListener("abort", cancel, { once: true });
  if (signal?.aborted) cancel();
  const timer = setTimeout(cancel, 90_000);
  try {
    const response = await fetch(`${apiBase()}${path}`, {
      method: "POST",
      cache: "no-store",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question: question.trim() }),
      signal: controller.signal,
    });
    if (!response.ok) {
      const messages: Record<number, string> = {
        404: "This dataset is no longer available.",
        413: "The question payload is too large.",
        422: "Check your question length and try again.",
      };
      throw new ApiError(
        response.status,
        messages[response.status] ??
          "Ask DataForge-AI is unavailable. Please retry.",
      );
    }
    const reader = response.body?.getReader();
    if (!reader) throw new ApiError(502, "The answer was empty. Please retry.");
    const decoder = new TextDecoder();
    let text = "",
      size = 0;
    try {
      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        size += value.byteLength;
        if (size > 1048576)
          throw new ApiError(
            502,
            "The answer exceeds the supported size limit.",
          );
        text += decoder.decode(value, { stream: true });
      }
      text += decoder.decode();
    } finally {
      await reader.cancel().catch(() => undefined);
      reader.releaseLock();
    }
    return validateAnswer(JSON.parse(text), datasetId);
  } catch (error) {
    if (error instanceof ApiError) throw error;
    throw new ApiError(
      controller.signal.aborted ? 408 : 0,
      controller.signal.aborted
        ? "The question timed out or was cancelled. Please retry."
        : "The answer could not be retrieved. Check your connection and retry.",
    );
  } finally {
    clearTimeout(timer);
    signal?.removeEventListener("abort", cancel);
  }
}
