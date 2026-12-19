import Ajv from "ajv/dist/2020";
import addFormats from "ajv-formats";
import schema from "@/types/openapi.json";
import type { Dataset, ResourceMap } from "@/types/api";

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
    this.name = "ApiError";
  }
}
export function errorForStatus(status: number): ApiError {
  const messages: Record<number, string> = {
    400: "The request could not be accepted. Check your file or selection and try again.",
    404: "This dataset is no longer available. Return to Datasets or upload it again.",
    413: "This file exceeds the server upload limit. Choose a smaller file.",
    422: "The server could not process this dataset. Check that it is a valid CSV or XLSX file.",
    408: "The request took too long. The server may still be processing; try again shortly.",
    0: "Cannot reach DataForge-AI. Check your connection and the API configuration, then retry.",
  };
  return new ApiError(
    status,
    messages[status] ??
      "DataForge-AI could not complete this request. Try again shortly.",
  );
}

const ajv = new Ajv({ strict: false, allErrors: false, validateFormats: true });
addFormats(ajv);
// Generated from the backend, not a second hand-maintained analytical contract.
const definitions = JSON.parse(
  JSON.stringify(schema.components.schemas).replaceAll(
    "#/components/schemas/",
    "#/$defs/",
  ),
);
ajv.addSchema({ $id: "dataforge-ai", $defs: definitions });
const modelNames: Record<keyof ResourceMap, string> = {
  dataset: "DatasetMetadata",
  preview: "DatasetPreview",
  profile: "DatasetProfile",
  quality: "DatasetQualityReport",
  "cleaning-plan": "CleaningPlan-Output",
  cleaned: "CleaningExecutionResult",
  eda: "EDAReport",
  visualizations: "VisualizationReport",
  insights: "InsightReport",
  report: "Report",
};
export function validateResponse<K extends keyof ResourceMap>(
  kind: K,
  value: unknown,
): ResourceMap[K] {
  const validate = ajv.getSchema(`dataforge-ai#/$defs/${modelNames[kind]}`);
  if (!validate?.(value))
    throw new ApiError(
      502,
      "The server returned an unexpected response. Retry or check that frontend and backend versions match.",
    );
  return value as ResourceMap[K];
}
export function apiBase(): string {
  const base = (process.env.NEXT_PUBLIC_API_BASE_URL || "/api/backend").replace(
    /\/$/,
    "",
  );
  if (!base.startsWith("/") && !/^https?:\/\//.test(base))
    throw errorForStatus(0);
  return base;
}
export function datasetPath(id: string, section?: keyof ResourceMap): string {
  if (
    !/^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/i.test(id)
  )
    throw errorForStatus(404);
  return `/datasets/${encodeURIComponent(id)}${section && section !== "dataset" ? `/${section}` : ""}`;
}
export async function request(
  path: string,
  method = "GET",
  body?: unknown,
): Promise<unknown> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 60_000);
  try {
    const response = await fetch(`${apiBase()}${path}`, {
      method,
      signal: controller.signal,
      cache: "no-store",
      ...(body === undefined
        ? {}
        : {
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(body),
          }),
    });
    if (!response.ok) throw errorForStatus(response.status);
    if (response.status === 204) return null;
    try {
      return await response.json();
    } catch {
      throw new ApiError(
        502,
        "The server returned an unreadable response. Please retry.",
      );
    }
  } catch (error) {
    if (error instanceof ApiError) throw error;
    throw errorForStatus(controller.signal.aborted ? 408 : 0);
  } finally {
    clearTimeout(timer);
  }
}
export const api = {
  async list(): Promise<Dataset[]> {
    const data = await request("/datasets");
    if (!Array.isArray(data))
      throw new ApiError(
        502,
        "The dataset list could not be read. Please retry.",
      );
    return data.map((item: unknown) => validateResponse("dataset", item));
  },
  async get<K extends keyof ResourceMap>(
    id: string,
    kind: K,
  ): Promise<ResourceMap[K]> {
    const result = validateResponse(kind, await request(datasetPath(id, kind)));
    if (result.dataset_id !== id)
      throw new ApiError(
        502,
        "The server returned a different dataset. Please retry.",
      );
    return result;
  },
  async delete(id: string): Promise<void> {
    await request(datasetPath(id), "DELETE");
  },
};
export function upload(
  file: File,
  onProgress: (progress: number | null) => void,
) {
  const xhr = new XMLHttpRequest();
  const promise = new Promise<Dataset>((resolve, reject) => {
    xhr.open("POST", `${apiBase()}/datasets/upload`);
    xhr.timeout = 120_000;
    xhr.upload.onprogress = (event) =>
      onProgress(
        event.lengthComputable
          ? Math.round((event.loaded / event.total) * 100)
          : null,
      );
    xhr.onerror = () => reject(errorForStatus(0));
    xhr.ontimeout = () => reject(errorForStatus(408));
    xhr.onabort = () =>
      reject(
        new ApiError(499, "Upload cancelled. Choose a file to try again."),
      );
    xhr.onload = () => {
      if (xhr.status < 200 || xhr.status >= 300) {
        reject(
          xhr.status === 404
            ? new ApiError(
                404,
                "The upload endpoint is unavailable. Check the frontend API configuration and restart the frontend server.",
              )
            : errorForStatus(xhr.status),
        );
        return;
      }
      try {
        resolve(validateResponse("dataset", JSON.parse(xhr.responseText)));
      } catch {
        reject(
          new ApiError(
            502,
            "The upload response could not be read. Check Datasets before trying again.",
          ),
        );
      }
    };
    const form = new FormData();
    form.append("file", file);
    xhr.send(form);
  });
  return { promise, abort: () => xhr.abort() };
}
