import { expect, test, type Page } from "@playwright/test";
import path from "node:path";

async function noPageOverflow(page: Page) {
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= window.innerWidth + 1,
    ),
  ).toBe(true);
}
for (const extension of ["csv", "xlsx"]) {
  test(`${extension.toUpperCase()} upload to report and confirmed deletion`, async ({
    page,
  }, testInfo) => {
    const errors: string[] = [];
    page.on("pageerror", (error) => errors.push(error.message));
    await page.goto("/");
    await expect(
      page.getByRole("heading", { name: /From raw data/ }),
    ).toBeVisible();
    await noPageOverflow(page);
    if (extension === "xlsx")
      await page.screenshot({
        path: testInfo.outputPath("home.png"),
        fullPage: true,
      });
    await page
      .getByLabel("Choose CSV or XLSX dataset")
      .setInputFiles(path.resolve(`.browser-artifacts/workflow.${extension}`));
    await expect(
      page.getByText("Dataset uploaded", { exact: true }),
    ).toBeVisible();
    await page
      .getByRole("link", { name: "Open dataset", exact: false })
      .click();
    await expect(
      page.getByRole("heading", { name: "Dataset overview", exact: true }),
    ).toBeVisible();
    await expect(page.getByText("Your dataset at a glance.")).toBeVisible();
    await noPageOverflow(page);
    const id = page.url().split("/").at(-1)!;
    const nav = page.getByRole("navigation", { name: "Dataset navigation" });
    const sections = [
      ["Profile", "Dataset profile", "Know every column"],
      ["Quality", "Data quality", "Issues to understand"],
      ["Cleaning", "Cleaning recommendations", "Recommended actions"],
      ["EDA", "Exploratory analysis", "Numeric distributions"],
      ["Visualizations", "Visual explorations", null],
      ["Report", "Analytical report", "Dataset overview"],
    ] as const;
    for (const [link, title, section] of sections) {
      await nav.getByRole("link", { name: link, exact: true }).click();
      await expect(
        page.getByRole("heading", { name: title, exact: true, level: 1 }),
      ).toBeVisible();
      await expect(
        page.getByText("Analysis available", { exact: false }),
      ).toBeVisible();
      if (section)
        await expect(
          page.getByRole("heading", { name: section, exact: true }).first(),
        ).toBeVisible();
      if (link === "Cleaning") {
        await expect(
          page.getByText("Recommendations are not executions"),
        ).toBeVisible();
        await expect(
          page.getByText("Data cleaned", { exact: true }),
        ).toHaveCount(0);
      }
      if (link === "Visualizations") {
        await expect(page.locator(".chart-card").first()).toBeVisible();
        await page.locator(".chart-card").first().scrollIntoViewIfNeeded();
        await expect(page.locator(".js-plotly-plot").first()).toBeVisible();
        await expect(
          page.getByText("This chart could not be displayed."),
        ).toHaveCount(0);
        await page
          .getByRole("button", { name: "Expand chart" })
          .first()
          .click();
        await expect(
          page.getByRole("button", { name: "Collapse chart" }),
        ).toBeVisible();
        await expect(
          page.locator('[data-title="Download plot as a PNG"]'),
        ).toHaveCount(0);
        if (extension === "xlsx") {
          for (const card of await page.locator(".chart-card").all()) {
            await card.scrollIntoViewIfNeeded();
            await expect(card.locator(".js-plotly-plot")).toBeVisible();
            await expect(card.getByRole("status")).toHaveCount(0);
            await expect(card.getByRole("alert")).toHaveCount(0);
          }
        }
      }
      if (link === "Report") {
        await expect(
          page
            .getByRole("navigation", { name: "Report contents" })
            .getByRole("link"),
        ).toHaveCount(10);
        await page
          .getByRole("navigation", { name: "Report contents" })
          .getByRole("link", { name: /Limitations/ })
          .click();
        await expect(
          page.getByRole("heading", { name: "Limitations", exact: true }),
        ).toBeVisible();
        await expect(
          page.getByText("private row-level text", { exact: false }),
        ).toHaveCount(0);
      }
      await noPageOverflow(page);
      if (
        extension === "xlsx" &&
        ["Profile", "Visualizations", "Report"].includes(link)
      )
        await page.screenshot({
          path: testInfo.outputPath(`${link.toLowerCase()}.png`),
          fullPage: link !== "Report",
        });
    }
    await page
      .getByRole("link", { name: "DataForge-AI dashboard", exact: true })
      .click();
    await page
      .getByRole("link", { name: "View all datasets", exact: true })
      .click();
    await expect(
      page.getByRole("heading", { name: "Your datasets" }),
    ).toBeVisible();
    const row = page
      .getByRole("row")
      .filter({ has: page.locator(`a[href="/datasets/${id}"]`) });
    await row
      .getByRole("button", {
        name: `Delete workflow.${extension}`,
        exact: true,
      })
      .click();
    await expect(page.getByRole("dialog")).toContainText(
      `workflow.${extension}`,
    );
    await noPageOverflow(page);
    await page.getByRole("button", { name: "Keep dataset" }).click();
    await expect(row).toBeVisible();
    await row
      .getByRole("button", {
        name: `Delete workflow.${extension}`,
        exact: true,
      })
      .click();
    await page
      .getByRole("button", { name: "Delete dataset", exact: true })
      .click();
    await expect(row).toHaveCount(0);
    await expect(
      page.getByRole("status").filter({ hasText: "was deleted" }),
    ).toBeVisible();
    expect(errors).toEqual([]);
  });
}
