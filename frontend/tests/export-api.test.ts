import { Blob as NodeBlob } from "node:buffer";
import { describe, expect, it, vi } from "vitest";
import {
  downloadPdf,
  exportDashboardPdf,
  exportFullReportPdf,
  exportVisualizationsPdf,
} from "@/lib/export-api";
import { dashboard } from "./dashboard-fixtures";

const run = () =>
  exportDashboardPdf(dashboard.dataset_id, dashboard.dashboard_id, 1);
function reply(
  body = "%PDF-1.7 test",
  headers: Record<string, string> = {},
  status = 200,
) {
  vi.stubGlobal("Blob", NodeBlob);
  vi.stubGlobal(
    "fetch",
    vi.fn().mockResolvedValue(
      new Response(body, {
        status,
        headers: { "content-type": "application/pdf", ...headers },
      }),
    ),
  );
}
describe("PDF download API", () => {
  it("requests saved version, preserves binary bytes and safe filename", async () => {
    reply(undefined, {
      "content-disposition": 'attachment; filename="dataforge-ai-Sales.pdf"',
    });
    const file = await run();
    expect(file.filename).toBe("dataforge-ai-Sales.pdf");
    expect(await file.blob.text()).toBe("%PDF-1.7 test");
    expect(fetch).toHaveBeenCalledWith(
      expect.stringContaining("/export/pdf?expected_version=1"),
      expect.objectContaining({
        cache: "no-store",
        headers: { Accept: "application/pdf" },
      }),
    );
  });
  it("requests the complete visualization PDF", async () => {
    reply(undefined, {
      "content-disposition":
        'attachment; filename="dataforge-ai-analysis-visualizations.pdf"',
    });
    const file = await exportVisualizationsPdf(dashboard.dataset_id);
    expect(file.filename).toBe("dataforge-ai-analysis-visualizations.pdf");
    expect(fetch).toHaveBeenCalledWith(
      expect.stringContaining("/visualizations/export/pdf"),
      expect.objectContaining({ headers: { Accept: "application/pdf" } }),
    );
  });
  it("requests the complete analytical report PDF", async () => {
    reply(undefined, {
      "content-disposition":
        'attachment; filename="dataforge-ai-analysis-full-report.pdf"',
    });
    const file = await exportFullReportPdf(dashboard.dataset_id);
    expect(file.filename).toBe("dataforge-ai-analysis-full-report.pdf");
    expect(fetch).toHaveBeenCalledWith(
      expect.stringContaining("/report/export/pdf"),
      expect.objectContaining({ headers: { Accept: "application/pdf" } }),
    );
  });
  it("rejects unsafe attachment names", async () => {
    reply(undefined, {
      "content-disposition": 'attachment; filename="../../secret.pdf"',
    });
    expect((await run()).filename).toBe("dataforge-ai-dashboard.pdf");
  });
  it.each([
    ["%PDF-1.7 test", { "content-type": "text/html" }, 502],
    ["not a PDF file", {}, 502],
    ["%PDF-1.7 test", { "content-length": "20971521" }, 413],
  ] as const)("validates binary responses", async (body, headers, status) => {
    reply(body, headers);
    await expect(run()).rejects.toMatchObject({ status });
  });
  it("bounds streamed bytes even without a length header", async () => {
    reply("%PDF-" + "a".repeat(20 * 1024 * 1024));
    await expect(run()).rejects.toMatchObject({ status: 413 });
  });
  it.each([404, 409, 422, 429, 500])("keeps %i errors safe", async (status) => {
    reply(
      JSON.stringify({
        detail: { code: "unknown", message: "private secret" },
      }),
      {},
      status,
    );
    await expect(run()).rejects.toMatchObject({ status });
    reply("private secret", {}, status);
    await expect(run()).rejects.not.toHaveProperty("message", "private secret");
  });
  it("explains artifact recovery", async () => {
    reply(
      JSON.stringify({ detail: { code: "export_artifacts_unavailable" } }),
      {},
      409,
    );
    await expect(run()).rejects.toThrow("Open Visualizations");
  });
  it("rejects invalid identities and versions before fetching", async () => {
    reply();
    await expect(
      exportDashboardPdf("invalid", dashboard.dashboard_id, 1),
    ).rejects.toThrow();
    await expect(
      exportDashboardPdf(dashboard.dataset_id, dashboard.dashboard_id, 0),
    ).rejects.toThrow();
    expect(fetch).not.toHaveBeenCalled();
  });
  it("handles network errors and cancellation", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new Error("private")));
    await expect(run()).rejects.toMatchObject({ status: 0 });
    const controller = new AbortController();
    controller.abort();
    await expect(
      exportDashboardPdf(
        dashboard.dataset_id,
        dashboard.dashboard_id,
        1,
        controller.signal,
      ),
    ).rejects.toMatchObject({ status: 408 });
  });
  it("removes download links and releases object URLs", () => {
    vi.useFakeTimers();
    const revoke = vi.fn();
    vi.stubGlobal("URL", {
      createObjectURL: vi.fn().mockReturnValue("blob:test"),
      revokeObjectURL: revoke,
    });
    const click = vi
      .spyOn(HTMLAnchorElement.prototype, "click")
      .mockImplementation(() => {});
    downloadPdf({
      blob: new Blob(["%PDF-"]),
      filename: "dataforge-ai-test.pdf",
    });
    expect(click).toHaveBeenCalledOnce();
    expect(document.querySelector("a[download]")).toBeNull();
    vi.runAllTimers();
    expect(revoke).toHaveBeenCalledWith("blob:test");
    click.mockRestore();
  });
});
