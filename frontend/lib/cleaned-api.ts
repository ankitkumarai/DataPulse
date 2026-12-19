import { apiBase, ApiError, datasetPath, validateResponse } from "./api";
import type { CleaningExecution } from "@/types/api";

const MAX_BYTES = 20 * 1024 * 1024;
const MIME = {
  csv: "text/csv",
  xlsx: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
};

async function send(path: string, options: RequestInit): Promise<Response> {
  const response = await fetch(`${apiBase()}${path}`, {
    ...options,
    cache: "no-store",
  });
  if (!response.ok) {
    const messages: Record<number, string> = {
      404: "This dataset or cleaned artifact is unavailable. Refresh and clean again.",
      409: "The plan or saved artifact changed. Refresh before cleaning again.",
      413: "This dataset exceeds the cleaned export limits. Use a smaller dataset.",
      422: "Cleaning or export validation failed. The original dataset is unchanged.",
      429: "Another cleaned export is in progress. Please retry shortly.",
    };
    throw new ApiError(
      response.status,
      messages[response.status] ??
        "Could not prepare the cleaned dataset. Please retry.",
    );
  }
  return response;
}

async function bounded<T>(
  work: (signal: AbortSignal) => Promise<T>,
  parentSignal?: AbortSignal,
): Promise<T> {
  const controller = new AbortController();
  const cancel = () => controller.abort();
  parentSignal?.addEventListener("abort", cancel, { once: true });
  if (parentSignal?.aborted) cancel();
  const timeout = setTimeout(() => controller.abort(), 120_000);
  try {
    return await work(controller.signal);
  } catch (error) {
    if (error instanceof ApiError) throw error;
    throw new ApiError(
      controller.signal.aborted ? 408 : 0,
      controller.signal.aborted
        ? "The request timed out. The server may still finish cleaning; refresh to check."
        : "Could not reach DataForge-AI or read its response. Please retry.",
    );
  } finally {
    clearTimeout(timeout);
    parentSignal?.removeEventListener("abort", cancel);
  }
}

export async function cleanDataset(
  id: string,
  planHash: string,
  parentSignal?: AbortSignal,
): Promise<CleaningExecution> {
  const path = datasetPath(id, "cleaned");
  if (!/^[a-f0-9]{64}$/.test(planHash))
    throw new ApiError(422, "Refresh to load a valid cleaning plan.");
  return bounded(async (signal) => {
    const response = await send(path, {
      method: "POST",
      signal,
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ expected_plan_hash: planHash }),
    });
    const result = validateResponse("cleaned", await response.json());
    if (
      result.dataset_id !== id ||
      result.plan_hash !== planHash ||
      result.status !== "completed" ||
      !result.result?.persisted ||
      !result.result.validation_result.passed ||
      result.artifacts.length !== 2
    )
      throw new ApiError(
        502,
        "The server did not confirm a validated cleaned artifact. Refresh before retrying.",
      );
    return result;
  }, parentSignal);
}

export async function fetchCleaned(
  id: string,
  execution: string,
  format: "csv" | "xlsx",
  parentSignal?: AbortSignal,
) {
  datasetPath(execution);
  const path = `${datasetPath(id, "cleaned")}/download?format=${format}&execution_id=${execution}`;
  return bounded(async (signal) => {
    const response = await send(path, {
      signal,
      headers: { Accept: MIME[format] },
    });
    if (
      response.headers.get("content-type")?.split(";")[0].trim() !==
      MIME[format]
    )
      throw new ApiError(
        502,
        "The download format was unexpected. Please retry.",
      );
    if (Number(response.headers.get("content-length")) > MAX_BYTES)
      throw new ApiError(413, "The cleaned file exceeds the download limit.");
    const reader = response.body?.getReader();
    if (!reader) throw new ApiError(502, "The cleaned download was empty.");
    const chunks: ArrayBuffer[] = [];
    let size = 0;
    try {
      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        size += value.byteLength;
        if (size > MAX_BYTES)
          throw new ApiError(
            413,
            "The cleaned file exceeds the download limit.",
          );
        chunks.push(value.slice().buffer);
      }
    } finally {
      await reader.cancel().catch(() => undefined);
      reader.releaseLock();
    }
    if (!size) throw new ApiError(502, "The cleaned download was empty.");
    const disposition = response.headers.get("content-disposition") ?? "";
    const match =
      /^attachment;\s*filename="([A-Za-z0-9_-]{1,68}\.(csv|xlsx))"$/.exec(
        disposition,
      );
    return {
      blob: new Blob(chunks, { type: MIME[format] }),
      filename: match?.[2] === format ? match[1] : `dataset_cleaned.${format}`,
    };
  }, parentSignal);
}
