import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { DashboardExport } from "@/components/dashboard-export";
import { ReportExport } from "@/components/report-export";
import {
  downloadPdf,
  exportDashboardPdf,
  exportFullReportPdf,
  type PdfDownload,
} from "@/lib/export-api";
import { dashboard } from "./dashboard-fixtures";
vi.mock("@/lib/export-api", () => ({
  exportDashboardPdf: vi.fn(),
  exportFullReportPdf: vi.fn(),
  downloadPdf: vi.fn(),
}));
const props = {
  datasetId: dashboard.dataset_id,
  dashboardId: dashboard.dashboard_id,
  version: 1,
};
beforeEach(() => vi.clearAllMocks());
it("prevents duplicate exports and announces success", async () => {
  let complete!: (file: PdfDownload) => void;
  vi.mocked(exportDashboardPdf).mockReturnValue(
    new Promise((resolve) => {
      complete = resolve;
    }),
  );
  render(<DashboardExport {...props} />);
  fireEvent.click(screen.getByRole("button", { name: "Export PDF" }));
  const pending = screen.getByRole("button", { name: /Generating PDF/ });
  expect(pending).toBeDisabled();
  fireEvent.click(pending);
  expect(exportDashboardPdf).toHaveBeenCalledOnce();
  await act(async () =>
    complete({ blob: new Blob(["%PDF-"]), filename: "dataforge-ai-test.pdf" }),
  );
  expect(downloadPdf).toHaveBeenCalledOnce();
  expect(screen.getByRole("status")).toHaveTextContent(
    "Dashboard PDF downloaded.",
  );
});
it("offers retry after a failed export", async () => {
  vi.mocked(exportDashboardPdf).mockRejectedValueOnce(new Error("failed"));
  render(<DashboardExport {...props} />);
  fireEvent.click(screen.getByRole("button", { name: "Export PDF" }));
  await waitFor(() => expect(screen.getByRole("alert")).toBeVisible());
  vi.mocked(exportDashboardPdf).mockResolvedValue({
    blob: new Blob(),
    filename: "dataforge-ai-test.pdf",
  });
  fireEvent.click(screen.getByRole("button", { name: /Retry/ }));
  await waitFor(() => expect(downloadPdf).toHaveBeenCalledOnce());
});
it("cancels pending downloads on navigation", () => {
  vi.mocked(exportDashboardPdf).mockReturnValue(new Promise(() => {}));
  const { unmount } = render(<DashboardExport {...props} />);
  fireEvent.click(screen.getByRole("button", { name: "Export PDF" }));
  const signal = vi.mocked(exportDashboardPdf).mock.calls[0][3];
  unmount();
  expect(signal?.aborted).toBe(true);
  expect(downloadPdf).not.toHaveBeenCalled();
});
it("downloads the complete report from the green report action", async () => {
  const file = {
    blob: new Blob(["%PDF-report"]),
    filename: "dataforge-ai-analysis-full-report.pdf",
  };
  vi.mocked(exportFullReportPdf).mockResolvedValue(file);
  render(<ReportExport datasetId={dashboard.dataset_id} />);
  const button = screen.getByRole("button", { name: "Download Full Report" });
  expect(button).toHaveClass("primary");
  fireEvent.click(button);
  await waitFor(() =>
    expect(exportFullReportPdf).toHaveBeenCalledWith(
      dashboard.dataset_id,
      expect.any(AbortSignal),
    ),
  );
  expect(downloadPdf).toHaveBeenCalledWith(file);
  expect(screen.getByRole("status")).toHaveTextContent(
    "Full report downloaded",
  );
});
