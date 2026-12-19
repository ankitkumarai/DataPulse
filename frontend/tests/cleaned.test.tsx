import { act, fireEvent, render, screen } from "@testing-library/react";
import { SWRConfig } from "swr";
import { beforeEach, expect, it, vi } from "vitest";
import { CleanedWorkflow } from "@/components/cleaned-workflow";
import { api, ApiError, validateResponse } from "@/lib/api";
import { cleanDataset, fetchCleaned } from "@/lib/cleaned-api";
import { downloadFile } from "@/lib/download";
import type { CleaningExecution } from "@/types/api";
import fixture from "../../docs/cleaned-export-example.json";
import { report } from "./fixtures";

vi.mock("@/lib/cleaned-api", () => ({
  cleanDataset: vi.fn(),
  fetchCleaned: vi.fn(),
}));
vi.mock("@/lib/download", () => ({ downloadFile: vi.fn() }));
const completed = validateResponse("cleaned", fixture);
const ready: CleaningExecution = {
  ...completed,
  status: "not_executed",
  result: null,
  artifacts: [],
  warnings: [],
};

function mount(record: CleaningExecution = ready) {
  vi.spyOn(api, "get").mockImplementation(async (_id, kind) =>
    kind === "quality" ? report.quality! : record,
  );
  return render(
    <SWRConfig value={{ provider: () => new Map(), shouldRetryOnError: false }}>
      <CleanedWorkflow id={ready.dataset_id} />
    </SWRConfig>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
});

it("shows the actual decision counts and a keyboard accessible execution control", async () => {
  mount();
  const button = await screen.findByRole("button", { name: "Clean Dataset" });
  button.focus();
  expect(button).toHaveFocus();
  expect(
    screen.getByText("Changes needing review").parentElement,
  ).toHaveTextContent("1");
  expect(screen.getByText("Changes skipped").parentElement).toHaveTextContent(
    "2",
  );
  expect(
    screen.queryByRole("button", { name: "Download cleaned CSV" }),
  ).toBeNull();
  expect(screen.getByText(/needs your review is left unchanged/)).toBeVisible();
  expect(
    screen.queryByRole("button", { name: "Refresh cleaning status" }),
  ).not.toBeInTheDocument();
});

it("announces synchronous work, prevents duplicate execution and renders the real audit", async () => {
  let finish!: (result: CleaningExecution) => void;
  vi.mocked(cleanDataset).mockReturnValue(
    new Promise((resolve) => {
      finish = resolve;
    }),
  );
  mount();
  fireEvent.click(await screen.findByRole("button", { name: "Clean Dataset" }));
  expect(screen.getByRole("status")).toHaveTextContent(
    "Cleaning, validating and preparing files",
  );
  const busy = screen.getByRole("button", { name: /Cleaning and preparing/ });
  expect(busy).toBeDisabled();
  fireEvent.click(busy);
  expect(cleanDataset).toHaveBeenCalledOnce();
  expect(cleanDataset).toHaveBeenCalledWith(
    ready.dataset_id,
    ready.plan_hash,
    expect.any(AbortSignal),
  );
  await act(async () => finish(completed));
  expect(screen.getByText("Clean dataset ready")).toBeVisible();
  expect(screen.getByText("Original rows").parentElement).toHaveTextContent(
    "101",
  );
  expect(screen.getByText("Cleaned rows").parentElement).toHaveTextContent(
    "100",
  );
  expect(
    screen.getByText("Actions actually applied").parentElement,
  ).toHaveTextContent("2");
  expect(
    screen.getByRole("button", { name: "Download cleaned CSV" }),
  ).toBeEnabled();
  expect(
    screen.getByRole("button", { name: "Download cleaned CSV" }).parentElement,
  ).toHaveClass("cleaned-download-actions");
  expect(screen.getByRole("status")).toHaveTextContent(
    "Dataset cleaned successfully",
  );
});

it("shows execution failure without offering a download", async () => {
  vi.mocked(cleanDataset).mockRejectedValue(
    new ApiError(422, "Validation failed; original unchanged."),
  );
  mount();
  fireEvent.click(await screen.findByRole("button", { name: "Clean Dataset" }));
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "Validation failed",
  );
  expect(screen.queryByText("Clean dataset ready")).toBeNull();
  expect(screen.getByRole("button", { name: "Clean Dataset" })).toBeEnabled();
});

it.each(["csv", "xlsx"] as const)(
  "downloads %s with scoped identity and announces success",
  async (format) => {
    const file = {
      blob: new Blob(["data"]),
      filename: `sample_cleaned.${format}`,
    };
    vi.mocked(fetchCleaned).mockResolvedValue(file);
    mount(completed);
    fireEvent.click(
      await screen.findByRole("button", {
        name:
          format === "csv" ? "Download cleaned CSV" : "Download cleaned Excel",
      }),
    );
    expect(await screen.findByText(/download started/)).toBeVisible();
    expect(fetchCleaned).toHaveBeenCalledWith(
      ready.dataset_id,
      completed.execution_id,
      format,
      expect.any(AbortSignal),
    );
    expect(downloadFile).toHaveBeenCalledWith(file);
  },
);

it("keeps download failures visible and recoverable", async () => {
  vi.mocked(fetchCleaned).mockRejectedValue(
    new ApiError(409, "The plan changed. Refresh before cleaning again."),
  );
  mount(completed);
  fireEvent.click(
    await screen.findByRole("button", { name: "Download cleaned CSV" }),
  );
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "The plan changed",
  );
  expect(downloadFile).not.toHaveBeenCalled();
  expect(
    screen.queryByRole("button", { name: "Refresh cleaning status" }),
  ).not.toBeInTheDocument();
});

it.each(["failed", "stale"] as const)(
  "never offers old downloads for %s status",
  async (status) => {
    mount({ ...ready, status });
    expect(await screen.findByRole("alert")).toBeVisible();
    expect(
      screen.queryByRole("button", { name: "Download cleaned CSV" }),
    ).toBeNull();
  },
);

it("explains zero changes while allowing portable downloads", async () => {
  mount({
    ...completed,
    result: { ...completed.result!, operations_applied: 0, audit_log: [] },
  });
  expect(
    await screen.findByText("No automatic cleaning changes were required."),
  ).toBeVisible();
  expect(
    screen.getByRole("button", { name: "Download cleaned Excel" }),
  ).toBeEnabled();
});

it("aborts work on navigation and does not start a late download", async () => {
  let finish!: (file: { blob: Blob; filename: string }) => void;
  vi.mocked(fetchCleaned).mockReturnValue(
    new Promise((resolve) => {
      finish = resolve;
    }),
  );
  const { unmount } = mount(completed);
  fireEvent.click(
    await screen.findByRole("button", { name: "Download cleaned CSV" }),
  );
  const signal = vi.mocked(fetchCleaned).mock.calls[0][3];
  unmount();
  expect(signal?.aborted).toBe(true);
  await act(async () => finish({ blob: new Blob(), filename: "sample.csv" }));
  expect(downloadFile).not.toHaveBeenCalled();
});
