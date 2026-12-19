import { describe, expect, it } from "vitest";
import { layoutError, place, reorder, ordered } from "@/lib/dashboard-layout";
import {
  dashboardLimits as limits,
  dashboardWidget as widget,
} from "./dashboard-fixtures";
describe("presentation layout", () => {
  it("places selected charts deterministically without overlaps", () => {
    const next = { ...widget, widget_id: "second", chart_id: "second" };
    expect(place(next, [widget], limits)).toEqual({ ...next, x: 6 });
    expect(
      place(
        { ...next, widget_id: "third", chart_id: "third" },
        [widget, { ...next, x: 6 }],
        limits,
      ),
    ).toMatchObject({ x: 0, y: 4 });
  });
  it.each([
    { x: -1 },
    { width: 0 },
    { height: 121 },
    { x: 8 },
    { y: 119 },
    { width: Number.NaN },
  ])("rejects invalid geometry %o", (changes) => {
    expect(layoutError([{ ...widget, ...changes }], limits)).not.toBeNull();
  });
  it("accepts independent fractional dimensions", () => {
    expect(
      layoutError(
        [{ ...widget, x: 0.125, y: 0.25, width: 5.375, height: 3.625 }],
        limits,
      ),
    ).toBeNull();
  });
  it("rejects overlap, duplicates, widget limit and full grid", () => {
    expect(
      layoutError(
        [widget, { ...widget, widget_id: "second", chart_id: "second", x: 5 }],
        limits,
      ),
    ).toMatch(/overlap/);
    expect(layoutError([widget, { ...widget, x: 6 }], limits)).toMatch(/once/);
    expect(layoutError([widget], { ...limits, max_widgets: 0 })).toMatch(
      /at most/,
    );
    expect(place(widget, [], { ...limits, max_rows: 3 })).toBeNull();
  });
  it("reorders reading order while preserving sizes", () => {
    const other = { ...widget, widget_id: "second", chart_id: "second", x: 6 };
    const result = reorder([widget, other], "second", -1, limits)!;
    expect(result.map((w) => w.widget_id)).toEqual(["second", "first"]);
    expect(result[0].width).toBe(6);
    expect(layoutError(result, limits)).toBeNull();
    expect(ordered([other, widget])).toEqual([widget, other]);
  });
});
