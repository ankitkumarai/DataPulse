import { apiBase, ApiError, datasetPath } from "./api";

const MAX_PDF_BYTES = 20 * 1024 * 1024;
export type PdfDownload = { blob: Blob; filename: string };
const messages: Record<string, string> = {
  export_artifacts_unavailable:
    "Chart artifacts are unavailable. Open Visualizations, then retry export.",
  export_version_conflict:
    "The saved dashboard changed. Reload this page before exporting.",
  export_chart_missing:
    "A generated chart is no longer available. Reload Visualizations and try again.",
  export_invalid_chart:
    "A chart cannot be rendered by the static PDF exporter.",
  export_readability_limit:
    "Some chart labels or notes are too long for a readable PDF.",
  export_page_limit: "The document exceeds the PDF page limit.",
  export_size_limit: "The generated PDF exceeds the file size limit.",
  export_timeout:
    "PDF generation took too long. Retry with a smaller dashboard.",
  export_busy: "Another PDF is being generated. Please retry shortly.",
};
async function failure(response: Response): Promise<ApiError> {
  let code: unknown;
  try {
    const value: unknown = await response.json();
    if (
      value &&
      typeof value === "object" &&
      "detail" in value &&
      value.detail &&
      typeof value.detail === "object" &&
      "code" in value.detail
    )
      code = value.detail.code;
  } catch {
    /* Return a safe status message for non-JSON proxy errors. */
  }
  const fallback =
    response.status === 404
      ? "This dataset or export is no longer available."
      : "Could not create the PDF. Please retry.";
  return new ApiError(
    response.status,
    typeof code === "string" ? (messages[code] ?? fallback) : fallback,
  );
}
async function exportPdf(
  path: string,
  fallbackFilename: string,
  signal?: AbortSignal,
): Promise<PdfDownload> {
  const controller = new AbortController();
  const cancel = () => controller.abort();
  signal?.addEventListener("abort", cancel, { once: true });
  if (signal?.aborted) controller.abort();
  const timeout = setTimeout(cancel, 130_000);
  try {
    const response = await fetch(`${apiBase()}${path}`, {
      signal: controller.signal,
      cache: "no-store",
      headers: { Accept: "application/pdf" },
    });
    if (!response.ok) throw await failure(response);
    if (
      response.headers.get("content-type")?.split(";")[0].trim() !==
      "application/pdf"
    )
      throw new ApiError(502, "The server did not return a PDF. Please retry.");
    if (Number(response.headers.get("content-length")) > MAX_PDF_BYTES)
      throw new ApiError(413, "The PDF exceeds the download size limit.");
    const reader = response.body?.getReader();
    if (!reader)
      throw new ApiError(502, "The PDF response was empty. Please retry.");
    const chunks: ArrayBuffer[] = [];
    let size = 0;
    try {
      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        size += value.byteLength;
        if (size > MAX_PDF_BYTES)
          throw new ApiError(413, "The PDF exceeds the download size limit.");
        chunks.push(value.slice().buffer);
      }
    } finally {
      await reader.cancel().catch(() => undefined);
      reader.releaseLock();
    }
    const blob = new Blob(chunks, { type: "application/pdf" });
    if (size < 10 || (await blob.slice(0, 5).text()) !== "%PDF-")
      throw new ApiError(502, "The PDF response was invalid. Please retry.");
    const disposition = response.headers.get("content-disposition") ?? "";
    const match =
      /^attachment;\s*filename="(dataforge-ai-[A-Za-z0-9_-]{1,64}\.pdf)"$/i.exec(
        disposition,
      );
    return { blob, filename: match?.[1] ?? fallbackFilename };
  } catch (error) {
    if (error instanceof ApiError) throw error;
    throw new ApiError(
      controller.signal.aborted ? 408 : 0,
      controller.signal.aborted
        ? "PDF download timed out or was cancelled. Please retry."
        : "Cannot reach DataForge-AI. Check your connection and retry export.",
    );
  } finally {
    clearTimeout(timeout);
    signal?.removeEventListener("abort", cancel);
  }
}

export async function exportDashboardPdf(
  datasetId: string,
  dashboardId: string,
  version: number,
  signal?: AbortSignal,
): Promise<PdfDownload> {
  datasetPath(dashboardId);
  if (!Number.isInteger(version) || version < 1)
    throw new ApiError(
      422,
      "The saved dashboard version is invalid. Reload the dashboard.",
    );
  const path = `${datasetPath(datasetId)}/dashboards/${dashboardId}/export/pdf?expected_version=${version}`;
  return exportPdf(path, "dataforge-ai-dashboard.pdf", signal);
}

export function exportVisualizationsPdf(
  datasetId: string,
  signal?: AbortSignal,
): Promise<PdfDownload> {
  return exportPdf(
    `${datasetPath(datasetId)}/visualizations/export/pdf`,
    "dataforge-ai-visualizations.pdf",
    signal,
  );
}

export function exportFullReportPdf(
  datasetId: string,
  signal?: AbortSignal,
): Promise<PdfDownload> {
  return exportPdf(
    `${datasetPath(datasetId)}/report/export/pdf`,
    "dataforge-ai-full-report.pdf",
    signal,
  );
}

export { downloadFile as downloadPdf } from "./download";
