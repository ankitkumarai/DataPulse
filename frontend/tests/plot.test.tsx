import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";
import Plot from "@/components/plot";
import * as module from "@/lib/plotly";
import { report } from "./fixtures";
const chart = report.visualizations!.charts[0];
it("applies dashboard appearance to a clone without changing analytical coordinates", () => {
  const original = JSON.stringify(chart.plotly_spec);
  const styled = module.plotArguments(chart, {
    colors: ["#ff0000"],
    background_color: "#eeeeee",
  });
  expect(styled.layout.title).toBeUndefined();
  expect(styled.layout.paper_bgcolor).toBe("#eeeeee");
  expect(styled.data[0]).toMatchObject({ marker: { color: "#ff0000" } });
  expect(JSON.stringify(chart.plotly_spec)).toBe(original);
  const pie = module.plotArguments(
    {
      ...chart,
      chart_type: "donut",
      plotly_spec: {
        data: [{ type: "pie", labels: ["Yes", "No"], values: [24, 26] }],
        layout: {},
      },
    },
    { colors: ["#ff0000", "#00ff00"] },
  );
  expect(pie.data[0]).toMatchObject({
    values: [24, 26],
    marker: { colors: ["#ff0000", "#00ff00"] },
  });
});
it("passes cloned backend data and layout to Plotly without analytical changes", async () => {
  const input = JSON.stringify(chart.plotly_spec);
  const newPlot = vi.fn().mockResolvedValue(undefined);
  const purge = vi.fn();
  const resize = vi.fn();
  vi.spyOn(module, "loadPlotly").mockResolvedValue({
    newPlot,
    purge,
    Plots: { resize },
  } as unknown as Awaited<ReturnType<typeof module.loadPlotly>>);
  const { unmount } = render(<Plot chart={chart} />);
  expect(screen.getByRole("status")).toHaveTextContent(
    "Loading interactive chart",
  );
  await waitFor(() => expect(newPlot).toHaveBeenCalled());
  expect(newPlot.mock.calls[0][1]).toEqual(chart.plotly_spec.data);
  expect(newPlot.mock.calls[0][2]).toEqual(chart.plotly_spec.layout);
  expect(newPlot.mock.calls[0][3].modeBarButtonsToRemove).toContain("toImage");
  expect(JSON.stringify(chart.plotly_spec)).toBe(input);
  unmount();
  expect(purge).toHaveBeenCalled();
});
it("shows Plotly failures and allows retry", async () => {
  const loader = vi
    .spyOn(module, "loadPlotly")
    .mockRejectedValue(new Error("internal path secret"));
  render(<Plot chart={chart} />);
  expect(await screen.findByRole("alert")).not.toHaveTextContent("secret");
  await userEvent.click(screen.getByRole("button", { name: "Retry chart" }));
  await waitFor(() => expect(loader).toHaveBeenCalledTimes(2));
});
it("rejects malformed Plotly specifications", () => {
  expect(() => module.plotArguments({ ...chart, plotly_spec: {} })).toThrow(
    "Invalid chart specification",
  );
});
it.each([
  ["pie", "pie"],
  ["donut", "pie"],
  ["area", "scatter"],
  ["correlation_heatmap", "heatmap"],
] as const)(
  "passes server-generated %s traces without changing data",
  (kind, traceType) => {
    const spec = { data: [{ type: traceType }], layout: {} };
    const result = module.plotArguments({
      ...chart,
      chart_type: kind,
      plotly_spec: spec,
    });
    expect(result.data).toEqual(spec.data);
    expect(result.data).not.toBe(spec.data);
    expect(() =>
      module.plotArguments({
        ...chart,
        chart_type: kind,
        plotly_spec: { data: [{ type: "surface" }], layout: {} },
      }),
    ).toThrow("Unsupported chart");
  },
);
it("handles a pending resize safely when navigation removes the chart", async () => {
  let resized: (() => void) | undefined;
  let rejectResize: ((reason: Error) => void) | undefined;
  vi.stubGlobal(
    "ResizeObserver",
    class {
      constructor(callback: () => void) {
        resized = callback;
      }
      observe() {}
      disconnect() {}
    },
  );
  vi.spyOn(HTMLElement.prototype, "getClientRects").mockReturnValue([
    new DOMRect(),
  ] as unknown as DOMRectList);
  const resize = vi.fn(
    () =>
      new Promise<void>((_resolve, reject) => {
        rejectResize = reject;
      }),
  );
  vi.spyOn(module, "loadPlotly").mockResolvedValue({
    newPlot: vi.fn().mockResolvedValue(undefined),
    purge: vi.fn(),
    Plots: { resize },
  } as unknown as Awaited<ReturnType<typeof module.loadPlotly>>);
  const { unmount } = render(<Plot chart={chart} />);
  await waitFor(() => expect(resized).toBeDefined());
  act(() => resized?.());
  expect(resize).toHaveBeenCalledTimes(1);
  unmount();
  await act(async () =>
    rejectResize?.(
      new Error("Resize must be passed a displayed plot div element."),
    ),
  );
});
