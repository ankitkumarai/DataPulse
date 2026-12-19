import type { ReactNode } from "react";
import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { SWRConfig } from "swr";
import { describe, expect, it, vi } from "vitest";
import { api, ApiError } from "@/lib/api";
import * as apiModule from "@/lib/api";
import { DatasetList } from "@/components/datasets";
import { Upload } from "@/components/upload";
import { DatasetPage } from "@/components/dataset-page";
import { DatasetContext } from "@/components/dataset-context";
import { dataset, preview, report } from "./fixtures";
const mockNavigation = vi.hoisted(() => ({ pathname: "" }));
vi.mock("next/navigation", () => ({
  usePathname: () => mockNavigation.pathname,
}));
function mount(node: ReactNode) {
  return render(
    <SWRConfig
      value={{
        provider: () => new Map(),
        dedupingInterval: 0,
        shouldRetryOnError: false,
      }}
    >
      {node}
    </SWRConfig>,
  );
}

describe("datasets", () => {
  it("shows loading", () => {
    vi.spyOn(api, "list").mockReturnValue(new Promise(() => {}));
    mount(<DatasetList />);
    expect(screen.getByRole("status")).toHaveTextContent(
      "Loading your datasets",
    );
  });
  it("shows empty state", async () => {
    vi.spyOn(api, "list").mockResolvedValue([]);
    mount(<DatasetList />);
    expect(await screen.findByText("Your workspace starts here")).toBeVisible();
  });
  it("shows errors with retry", async () => {
    vi.spyOn(api, "list").mockRejectedValue(
      new ApiError(500, "Try again shortly."),
    );
    mount(<DatasetList />);
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Try again shortly",
    );
    expect(screen.getByRole("button", { name: "Retry" })).toBeVisible();
  });
  it("renders and searches metadata only", async () => {
    vi.spyOn(api, "list").mockResolvedValue([dataset]);
    mount(<DatasetList />);
    expect(await screen.findByText(dataset.original_filename)).toBeVisible();
    await userEvent.type(
      screen.getByRole("textbox", { name: "Search dataset names" }),
      "absent",
    );
    expect(screen.getByText("No matching datasets")).toBeVisible();
  });
  it("requires confirmation before deletion", async () => {
    let removed = false;
    vi.spyOn(api, "list").mockImplementation(async () =>
      removed ? [] : [dataset],
    );
    const remove = vi.spyOn(api, "delete").mockImplementation(async () => {
      removed = true;
    });
    mount(<DatasetList />);
    await userEvent.click(
      await screen.findByRole("button", {
        name: `Delete ${dataset.original_filename}`,
      }),
    );
    expect(remove).not.toHaveBeenCalled();
    expect(screen.getByRole("dialog")).toHaveTextContent(
      dataset.original_filename,
    );
    await userEvent.click(screen.getByRole("button", { name: "Keep dataset" }));
    expect(remove).not.toHaveBeenCalled();
    await userEvent.click(
      screen.getByRole("button", {
        name: `Delete ${dataset.original_filename}`,
      }),
    );
    await userEvent.click(
      screen.getByRole("button", { name: "Delete dataset" }),
    );
    await waitFor(() =>
      expect(remove).toHaveBeenCalledWith(dataset.dataset_id),
    );
    expect(await screen.findByRole("status")).toHaveTextContent("was deleted");
    expect(screen.getByText("Your workspace starts here")).toBeVisible();
  });
  it("renders hostile filenames as text", async () => {
    vi.spyOn(api, "list").mockResolvedValue([
      { ...dataset, original_filename: '<img src=x onerror="alert(1)">.csv' },
    ]);
    const { container } = mount(<DatasetList />);
    await screen.findByText('<img src=x onerror="alert(1)">.csv');
    expect(container.querySelector("img")).toBeNull();
  });
});
describe("upload", () => {
  it("opens the file picker from the whole drop zone with mouse or keyboard", async () => {
    mount(<Upload />);
    const picker = screen.getByLabelText("Choose CSV or XLSX dataset");
    const open = vi.spyOn(picker, "click").mockImplementation(() => {});
    await userEvent.click(screen.getByText("Drop your dataset here"));
    expect(open).toHaveBeenCalledOnce();
    screen.getByRole("button", { name: "Choose a dataset to upload" }).focus();
    await userEvent.keyboard("{Enter}");
    expect(open).toHaveBeenCalledTimes(2);
  });
  it("uploads immediately after file selection without a confirmation button", async () => {
    vi.spyOn(apiModule, "upload").mockReturnValue({
      promise: Promise.resolve(dataset),
      abort: vi.fn(),
    });
    mount(<Upload />);
    await userEvent.upload(
      screen.getByLabelText("Choose CSV or XLSX dataset"),
      new File(["a,b\n1,2"], "selected.csv"),
    );
    expect(await screen.findByText("Dataset uploaded")).toBeVisible();
    expect(
      screen.getByRole("button", { name: "Choose a dataset to upload" }),
    ).toBeVisible();
    expect(screen.queryByText("selected.csv")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Upload dataset" })).toBeNull();
  });
  it("rejects unsupported extension", async () => {
    mount(<Upload />);
    await userEvent
      .setup({ applyAccept: false })
      .upload(
        screen.getByLabelText("Choose CSV or XLSX dataset"),
        new File(["text"], "script.html"),
      );
    expect(screen.getByRole("alert")).toHaveTextContent(
      "Choose a CSV or XLSX file",
    );
  });
  it("rejects an empty file", async () => {
    mount(<Upload />);
    await userEvent.upload(
      screen.getByLabelText("Choose CSV or XLSX dataset"),
      new File([], "empty.csv"),
    );
    expect(screen.getByRole("alert")).toHaveTextContent("file is empty");
  });
  it("supports drag and drop and uploads immediately", async () => {
    vi.spyOn(apiModule, "upload").mockReturnValue({
      promise: Promise.resolve(dataset),
      abort: vi.fn(),
    });
    mount(<Upload />);
    fireEvent.drop(
      screen.getByRole("button", { name: "Choose a dataset to upload" }),
      {
        dataTransfer: { files: [new File(["a\n1"], "dropped.csv")] },
      },
    );
    expect(await screen.findByText("Dataset uploaded")).toBeVisible();
  });
  it("uploads successfully", async () => {
    vi.spyOn(apiModule, "upload").mockReturnValue({
      promise: Promise.resolve(dataset),
      abort: vi.fn(),
    });
    mount(<Upload />);
    await userEvent.upload(
      screen.getByLabelText("Choose CSV or XLSX dataset"),
      new File(["a\n1"], "ok.csv"),
    );
    expect(await screen.findByText("Dataset uploaded")).toBeVisible();
    expect(screen.getByRole("link", { name: /Open dataset/ })).toHaveAttribute(
      "href",
      `/datasets/${dataset.dataset_id}`,
    );
    await userEvent.click(
      screen.getByRole("button", { name: "Dismiss uploaded dataset" }),
    );
    expect(screen.queryByText("Dataset uploaded")).not.toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Choose a dataset to upload" }),
    ).toBeVisible();
  });
  it("shows failure and retry", async () => {
    vi.spyOn(apiModule, "upload").mockImplementation(() => ({
      promise: Promise.reject(new ApiError(422, "Invalid spreadsheet")),
      abort: vi.fn(),
    }));
    mount(<Upload />);
    await userEvent.upload(
      screen.getByLabelText("Choose CSV or XLSX dataset"),
      new File(["bad"], "bad.xlsx"),
    );
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Invalid spreadsheet",
    );
    expect(screen.getByRole("button", { name: "Retry" })).toBeEnabled();
  });
  it("uses real transfer progress without claiming analysis is complete", async () => {
    let progress: ((value: number | null) => void) | undefined;
    vi.spyOn(apiModule, "upload").mockImplementation((_file, callback) => {
      progress = callback;
      return { promise: new Promise(() => {}), abort: vi.fn() };
    });
    mount(<Upload />);
    await userEvent.upload(
      screen.getByLabelText("Choose CSV or XLSX dataset"),
      new File(["a\n1"], "wait.csv"),
    );
    act(() => progress?.(100));
    expect(screen.getByRole("status")).toHaveTextContent(
      "Waiting for server validation",
    );
    expect(
      screen.getByRole("button", { name: "Choose a dataset to upload" }),
    ).toBeDisabled();
  });
});
describe("dataset workspace", () => {
  it("renders overview metrics from the report", async () => {
    vi.spyOn(api, "get").mockImplementation(async (_id, kind) =>
      kind === "preview" ? (preview as never) : (report as never),
    );
    mount(<DatasetPage id={dataset.dataset_id} tab="overview" />);
    expect(await screen.findByText("Your dataset at a glance.")).toBeVisible();
    expect(screen.getByText(String(report.dataset.row_count))).toBeVisible();
    expect(screen.getByRole("region", { name: "Columns" })).toHaveTextContent(
      report.schema_profile.columns[0].column_name,
    );
    expect(
      screen.queryByRole("button", { name: "Refresh results" }),
    ).not.toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: /View complete analytical report/ }),
    ).toHaveAttribute("href", `/datasets/${dataset.dataset_id}/report`);
    const sample = await screen.findByRole("region", {
      name: "Sample data preview",
    });
    expect(sample.querySelectorAll("tbody tr")).toHaveLength(5);
    expect(sample).toHaveTextContent("Asha");
    expect(sample).toHaveTextContent("Missing");
    expect(sample).toHaveTextContent("Empty");
  });
  it("provides all dataset navigation routes", async () => {
    mockNavigation.pathname = `/datasets/${dataset.dataset_id}`;
    vi.spyOn(api, "get").mockResolvedValue(dataset);
    mount(<DatasetContext id={dataset.dataset_id}>Content</DatasetContext>);
    const navigation = await screen.findByRole("navigation", {
      name: "Dataset navigation",
    });
    expect(screen.queryByText("Uploaded")).not.toBeInTheDocument();
    expect(navigation.querySelectorAll("a")).toHaveLength(9);
    expect(
      screen.queryByRole("link", { name: "Insights" }),
    ).not.toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: "Ask DataForge-AI" }),
    ).toHaveAttribute("href", `/datasets/${dataset.dataset_id}/ask`);
    expect(screen.getByRole("link", { name: "Dashboards" })).toHaveAttribute(
      "href",
      `/datasets/${dataset.dataset_id}/dashboards`,
    );
    expect(screen.getByRole("link", { name: "Profile" })).toHaveAttribute(
      "href",
      `/datasets/${dataset.dataset_id}/profile`,
    );
  });
  it("shows the full report download beside the filename only on the report tab", async () => {
    vi.spyOn(api, "get").mockResolvedValue(dataset);
    mockNavigation.pathname = `/datasets/${dataset.dataset_id}/report`;
    const view = mount(
      <DatasetContext id={dataset.dataset_id}>Content</DatasetContext>,
    );
    expect(
      await screen.findByRole("button", { name: "Download Full Report" }),
    ).toBeVisible();
    view.unmount();

    mockNavigation.pathname = `/datasets/${dataset.dataset_id}/profile`;
    mount(<DatasetContext id={dataset.dataset_id}>Content</DatasetContext>);
    expect(
      await screen.findByRole("heading", { name: dataset.original_filename }),
    ).toBeVisible();
    expect(
      screen.queryByRole("button", { name: "Download Full Report" }),
    ).not.toBeInTheDocument();
  });
});
