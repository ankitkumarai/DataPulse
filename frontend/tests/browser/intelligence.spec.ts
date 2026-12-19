import { expect, test } from "@playwright/test";
import path from "node:path";
import type { VisualizationReport } from "@/types/api";

test("new chart families render, filter, save, reopen and export", async ({
  page,
}, testInfo) => {
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.goto("/datasets");
  await page
    .getByLabel("Choose CSV or XLSX dataset")
    .setInputFiles(path.resolve(".browser-artifacts/intelligence.xlsx"));
  await page.getByRole("link", { name: /Open dataset/ }).click();
  await expect(
    page.getByRole("heading", { name: "Dataset overview", exact: true }),
  ).toBeVisible();
  const uid = page.url().split("/").at(-1)!;
  const api = `/api/backend/datasets/${uid}`;
  const response = await page.request.get(`${api}/visualizations`);
  expect(response.ok()).toBe(true);
  const report = (await response.json()) as VisualizationReport;
  const selected = ["donut", "area", "correlation_heatmap"].map((kind) => {
    const chart = report.charts.find((item) => item.chart_type === kind);
    expect(chart).toBeDefined();
    return chart!;
  });
  await page.goto(`/datasets/${uid}/visualizations`);
  for (const chart of selected) {
    await page.getByLabel("Analytical perspective").selectOption(chart.intent!);
    const card = page.locator(`[id="chart-${chart.chart_id}"]`);
    await card.scrollIntoViewIfNeeded();
    await expect(card.locator(".js-plotly-plot")).toBeVisible();
    await expect(card.getByRole("alert")).toHaveCount(0);
  }
  await page.goto(`/datasets/${uid}/dashboards/new`);
  await page.getByLabel("Dashboard name").fill("New chart families");
  for (const chart of selected)
    await page
      .getByRole("button", { name: `Add ${chart.title}`, exact: true })
      .click();
  await page.getByRole("button", { name: "Save dashboard" }).click();
  await expect(page).toHaveURL(/dashboards\/[a-f0-9-]{36}$/);
  await page.reload();
  await expect(page.locator(".dashboard-widget")).toHaveCount(3);
  for (const widget of await page.locator(".dashboard-widget").all()) {
    await widget.scrollIntoViewIfNeeded();
    await expect(widget.locator(".js-plotly-plot")).toBeVisible();
  }
  await expect(page.locator(".dashboard-widget")).toHaveCount(3);
  const downloading = page.waitForEvent("download");
  await page.getByRole("button", { name: "Export PDF" }).click();
  const download = await downloading;
  await download.saveAs(testInfo.outputPath("new-chart-families.pdf"));
  expect(await download.failure()).toBeNull();
  expect(errors).toEqual([]);
  expect((await page.request.delete(api)).ok()).toBe(true);
});
