import type { ReactNode } from "react";
import {
  fireEvent,
  render,
  screen,
  within,
  waitFor,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { SWRConfig } from "swr";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { DashboardList } from "@/components/dashboard-list";
import { DashboardEditor } from "@/components/dashboard-workspace";
import { DashboardCanvas } from "@/components/dashboard-canvas";
import { dashboardApi } from "@/lib/dashboard-api";
import { ApiError } from "@/lib/api";
import {
  dashboard,
  dashboardCollection,
  dashboardLimits,
  dashboardWidget,
} from "./dashboard-fixtures";
import { report } from "./fixtures";
const router = vi.hoisted(() => ({ push: vi.fn(), replace: vi.fn() }));
vi.mock("next/navigation", () => ({ useRouter: () => router }));
vi.mock("next/dynamic", () => ({
  default: () =>
    function MockPlot() {
      return <div role="img" aria-label="Generated chart" />;
    },
}));
const charts = report.visualizations!;
const id = dashboard.dataset_id;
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
function editor(initial = dashboard, editing = true) {
  return mount(
    <DashboardEditor
      datasetId={id}
      initial={initial}
      limits={dashboardLimits}
      visualizations={charts}
      initiallyEditing={editing}
    />,
  );
}
beforeEach(() => {
  router.push.mockClear();
  router.replace.mockClear();
});
describe("dashboard list", () => {
  it("shows loading", () => {
    vi.spyOn(dashboardApi, "list").mockReturnValue(new Promise(() => {}));
    mount(<DashboardList datasetId={id} />);
    expect(screen.getByRole("status")).toHaveTextContent("Loading dashboards");
  });
  it("shows empty state and create entry point", async () => {
    vi.spyOn(dashboardApi, "list").mockResolvedValue({
      ...dashboardCollection,
      dashboards: [],
    });
    mount(<DashboardList datasetId={id} />);
    expect(await screen.findByText("No dashboards yet")).toBeVisible();
    expect(
      screen.getByRole("link", { name: "Create dashboard" }),
    ).toHaveAttribute("href", `/datasets/${id}/dashboards/new`);
  });
  it("shows API errors", async () => {
    vi.spyOn(dashboardApi, "list").mockRejectedValue(
      new ApiError(500, "Try again"),
    );
    mount(<DashboardList datasetId={id} />);
    expect(await screen.findByRole("alert")).toHaveTextContent("Try again");
  });
  it("requires deletion confirmation and keeps success visible for the last item", async () => {
    let deleted = false;
    vi.spyOn(dashboardApi, "list").mockImplementation(async () => ({
      ...dashboardCollection,
      dashboards: deleted ? [] : [dashboard],
    }));
    const remove = vi
      .spyOn(dashboardApi, "delete")
      .mockImplementation(async () => {
        deleted = true;
      });
    mount(<DashboardList datasetId={id} />);
    await userEvent.click(
      await screen.findByRole("button", { name: "Delete Sales overview" }),
    );
    expect(remove).not.toHaveBeenCalled();
    expect(screen.getByRole("dialog")).toHaveTextContent("Sales overview");
    await userEvent.click(
      screen.getByRole("button", { name: "Keep dashboard" }),
    );
    expect(remove).not.toHaveBeenCalled();
    await userEvent.click(
      screen.getByRole("button", { name: "Delete Sales overview" }),
    );
    await userEvent.click(
      screen.getByRole("button", { name: "Delete dashboard" }),
    );
    expect(
      await screen.findByText("Sales overview was deleted."),
    ).toBeVisible();
    expect(await screen.findByText("No dashboards yet")).toBeVisible();
    expect(remove).toHaveBeenCalledWith(id, dashboard.dashboard_id);
  });
  it("keeps failed deletion open for retry", async () => {
    vi.spyOn(dashboardApi, "list").mockResolvedValue(dashboardCollection);
    vi.spyOn(dashboardApi, "delete").mockRejectedValue(
      new ApiError(500, "Retry deletion"),
    );
    mount(<DashboardList datasetId={id} />);
    await userEvent.click(
      await screen.findByRole("button", { name: "Delete Sales overview" }),
    );
    await userEvent.click(
      screen.getByRole("button", { name: "Delete dashboard" }),
    );
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Retry deletion",
    );
    expect(screen.getByRole("dialog")).toBeVisible();
  });
});
describe("dashboard builder", () => {
  it("edits chart titles and saves border, background and palette without changing generated charts", async () => {
    const original = JSON.stringify(charts);
    const update = vi
      .spyOn(dashboardApi, "update")
      .mockResolvedValue({ ...dashboard, version: 2 });
    editor();
    const title = screen.getByLabelText(
      `Chart title: ${charts.charts[0].title}`,
    );
    await userEvent.clear(title);
    await userEvent.type(title, "Customer purchases");
    await userEvent.click(
      screen.getByRole("button", { name: "Chart options 1" }),
    );
    await userEvent.click(screen.getByLabelText("Add border"));
    fireEvent.change(screen.getByLabelText("Border color"), {
      target: { value: "#123456" },
    });
    await userEvent.click(screen.getByLabelText("Add background"));
    fireEvent.change(screen.getByLabelText("Background color"), {
      target: { value: "#f0f0f0" },
    });
    fireEvent.change(screen.getByLabelText("Chart color 1"), {
      target: { value: "#ff0000" },
    });
    await userEvent.click(
      screen.getByRole("button", { name: "Close chart options" }),
    );
    await userEvent.click(
      screen.getByRole("button", { name: "Save dashboard" }),
    );
    await waitFor(() =>
      expect(update).toHaveBeenCalledWith(
        id,
        dashboard.dashboard_id,
        expect.objectContaining({
          widgets: [
            expect.objectContaining({
              title: "Customer purchases",
              border_color: "#123456",
              background_color: "#f0f0f0",
              colors: ["#ff0000", "#ff7f0e", "#167b66"],
            }),
          ],
        }),
      ),
    );
    expect(JSON.stringify(charts)).toBe(original);
  });
  it("browses previews, adds and removes charts without saving", async () => {
    const create = vi.spyOn(dashboardApi, "create");
    mount(
      <DashboardEditor
        datasetId={id}
        limits={dashboardLimits}
        visualizations={charts}
      />,
    );
    const library = screen.getByRole("complementary", {
      name: "Available charts",
    });
    expect(screen.getByLabelText("Dashboard builder")).toHaveClass(
      "is-fullscreen",
    );
    await userEvent.click(
      within(library).getAllByRole("button", { name: /Preview / })[0],
    );
    expect(
      await within(screen.getByRole("dialog")).findByRole("img", {
        name: "Generated chart",
      }),
    ).toBeVisible();
    await userEvent.click(
      screen.getByRole("button", { name: "Close chart preview" }),
    );
    const transferred = new Map<string, string>();
    const dataTransfer = {
      effectAllowed: "none",
      dropEffect: "none",
      setData: (type: string, value: string) => transferred.set(type, value),
      getData: (type: string) => transferred.get(type) ?? "",
    };
    fireEvent.dragStart(
      screen.getByLabelText(`Drag ${charts.charts[0].title} to dashboard`),
      { dataTransfer },
    );
    fireEvent.drop(screen.getByLabelText("Dashboard canvas"), {
      dataTransfer,
      clientX: 0,
      clientY: 0,
    });
    expect(
      screen.getByRole("button", { name: `Add ${charts.charts[0].title}` }),
    ).toBeDisabled();
    fireEvent.drop(screen.getByLabelText("Dashboard canvas"), { dataTransfer });
    expect(screen.getAllByRole("region", { name: /Widget/ })).toHaveLength(1);
    expect(screen.getByRole("alert")).toHaveTextContent(
      "already on the dashboard",
    );
    fireEvent.drop(screen.getByLabelText("Dashboard canvas"), {
      dataTransfer: { getData: () => "unknown-chart" },
    });
    expect(screen.getAllByRole("region", { name: /Widget/ })).toHaveLength(1);
    await userEvent.click(
      screen.getByRole("button", { name: "Chart options 1" }),
    );
    await userEvent.click(
      screen.getByRole("button", { name: "Remove widget 1" }),
    );
    expect(screen.getByText("Drag your charts here")).toBeVisible();
    expect(create).not.toHaveBeenCalled();
  });
  it("moves and resizes through keyboard accessible layout controls", async () => {
    editor();
    await userEvent.click(
      screen.getByRole("button", { name: "Chart options 1" }),
    );
    await userEvent.click(screen.getByText("Size and position"));
    const region = screen.getByRole("region", {
      name: `Widget 1: ${charts.charts[0].title}`,
    });
    const x = within(region).getByLabelText("Column (zero-based)");
    await userEvent.clear(x);
    await userEvent.type(x, "3");
    const width = within(region).getByLabelText("Width");
    await userEvent.clear(width);
    await userEvent.type(width, "9");
    await userEvent.click(
      within(region).getByRole("button", { name: "Apply layout" }),
    );
    expect(region.style.width).toContain("0.75");
    expect(region.style.left).toContain("0.25");
  });
  it("rejects overlapping placement", async () => {
    editor({
      ...dashboard,
      widgets: [
        dashboardWidget,
        {
          ...dashboardWidget,
          widget_id: "second",
          chart_id: charts.charts[1].chart_id,
          x: 6,
        },
      ],
    });
    await userEvent.click(
      screen.getByRole("button", { name: "Chart options 1" }),
    );
    await userEvent.click(screen.getAllByText("Size and position")[0]);
    const first = screen.getAllByRole("region", { name: /Widget/ })[0];
    const x = within(first).getByLabelText("Column (zero-based)");
    await userEvent.clear(x);
    await userEvent.type(x, "1");
    await userEvent.click(
      within(first).getByRole("button", { name: "Apply layout" }),
    );
    expect(screen.getByRole("alert")).toHaveTextContent("overlap");
  });
  it("creates an empty dashboard explicitly", async () => {
    const create = vi
      .spyOn(dashboardApi, "create")
      .mockResolvedValue({ ...dashboard, widgets: [] });
    mount(
      <DashboardEditor
        datasetId={id}
        limits={dashboardLimits}
        visualizations={{ ...charts, charts: [] }}
      />,
    );
    expect(screen.getByText("No charts available")).toBeVisible();
    await userEvent.click(
      screen.getByRole("button", { name: "Save dashboard" }),
    );
    expect(await screen.findByText("Dashboard saved.")).toBeVisible();
    expect(create).toHaveBeenCalledWith(id, {
      name: "Untitled dashboard",
      description: "",
      widgets: [],
    });
    expect(router.replace).toHaveBeenCalledWith(
      `/datasets/${id}/dashboards/${dashboard.dashboard_id}`,
    );
  });
  it("preserves a failed save draft and retries with the expected version", async () => {
    const update = vi
      .spyOn(dashboardApi, "update")
      .mockRejectedValueOnce(new ApiError(500, "Save failed safely"))
      .mockResolvedValue({ ...dashboard, name: "Changed", version: 2 });
    editor();
    const name = screen.getByLabelText("Dashboard name");
    await userEvent.clear(name);
    await userEvent.type(name, "Changed");
    await userEvent.click(
      screen.getByRole("button", { name: "Save dashboard" }),
    );
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Save failed safely",
    );
    expect(name).toHaveValue("Changed");
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByText("Dashboard saved.")).toBeVisible();
    expect(update).toHaveBeenCalledTimes(2);
    expect(update).toHaveBeenLastCalledWith(
      id,
      dashboard.dashboard_id,
      expect.objectContaining({ name: "Changed", version: 1 }),
    );
    expect(
      screen.queryByRole("button", { name: "Remove widget 1" }),
    ).toBeNull();
  });
  it("retains a conflict draft until explicit reload of the latest version", async () => {
    vi.spyOn(dashboardApi, "update").mockRejectedValue(
      new ApiError(409, "Conflict"),
    );
    const get = vi
      .spyOn(dashboardApi, "get")
      .mockResolvedValue({ ...dashboard, name: "Other session", version: 2 });
    editor();
    await userEvent.type(screen.getByLabelText("Dashboard name"), " draft");
    await userEvent.click(
      screen.getByRole("button", { name: "Save dashboard" }),
    );
    await userEvent.click(
      await screen.findByRole("button", {
        name: "Discard draft and load latest",
      }),
    );
    await waitFor(() =>
      expect(screen.getByLabelText("Dashboard name")).toHaveValue(
        "Other session",
      ),
    );
    expect(get).toHaveBeenCalledWith(id, dashboard.dashboard_id);
  });
  it("cancels changes without persisting", async () => {
    const update = vi.spyOn(dashboardApi, "update");
    editor();
    await userEvent.type(screen.getByLabelText("Dashboard name"), " draft");
    await userEvent.click(
      screen.getByRole("button", { name: "Cancel changes" }),
    );
    expect(
      screen.getByRole("heading", { name: "Sales overview" }),
    ).toBeVisible();
    expect(update).not.toHaveBeenCalled();
    await userEvent.click(
      screen.getByRole("button", { name: "Edit dashboard" }),
    );
    expect(screen.getByLabelText("Dashboard name")).toHaveValue(
      "Sales overview",
    );
  });
  it("shows pending save state", async () => {
    vi.spyOn(dashboardApi, "update").mockReturnValue(new Promise(() => {}));
    editor();
    await userEvent.click(
      screen.getByRole("button", { name: "Save dashboard" }),
    );
    expect(screen.getByRole("button", { name: "Saving…" })).toBeDisabled();
    expect(screen.getByLabelText("Dashboard name")).toBeDisabled();
  });
  it("renders text safely and prevents accidental editing in view mode", async () => {
    const { container } = editor(
      { ...dashboard, name: '<img src=x onerror="alert(1)">' },
      false,
    );
    expect(
      screen.getByRole("heading", { name: '<img src=x onerror="alert(1)">' }),
    ).toBeVisible();
    expect(container.querySelector("img")).toBeNull();
    expect(
      await screen.findByRole("img", { name: "Generated chart" }),
    ).toBeVisible();
    expect(screen.queryByRole("button", { name: /Drag widget/ })).toBeNull();
  });
  it("explains unavailable saved chart references", () => {
    mount(
      <DashboardCanvas
        widgets={[dashboardWidget]}
        charts={[]}
        limits={dashboardLimits}
        editing={false}
        change={vi.fn()}
        remove={vi.fn()}
      />,
    );
    expect(screen.getByText("Chart unavailable")).toBeVisible();
  });
});
