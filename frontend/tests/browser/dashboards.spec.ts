import { expect, test, type Page } from "@playwright/test";
import path from "node:path";
import { readFile } from "node:fs/promises";
async function contained(page: Page) {
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth + 1,
    ),
  ).toBe(true);
}
for (const extension of ["csv", "xlsx"]) {
  test(`${extension.toUpperCase()} dashboard create, reload, layout edit and delete`, async ({
    page,
  }, testInfo) => {
    const errors: string[] = [];
    page.on("pageerror", (error) => errors.push(error.message));
    await page.goto("/datasets");
    await page
      .getByLabel("Choose CSV or XLSX dataset")
      .setInputFiles(path.resolve(`.browser-artifacts/workflow.${extension}`));
    await page.getByRole("link", { name: /Open dataset/ }).click();
    await expect(
      page.getByRole("heading", { name: "Dataset overview", exact: true }),
    ).toBeVisible();
    const datasetId = page.url().split("/").at(-1)!;
    const api = `/api/backend/datasets/${datasetId}`;
    const beforeCharts = await (
      await page.request.get(`${api}/visualizations`)
    ).json();
    const beforeProfile = await (
      await page.request.get(`${api}/profile`)
    ).json();
    const nav = page.getByRole("navigation", { name: "Dataset navigation" });
    for (const section of [
      "Profile",
      "Quality",
      "Cleaning",
      "EDA",
      "Visualizations",
    ]) {
      await nav.getByRole("link", { name: section, exact: true }).click();
      await expect(
        nav.getByRole("link", { name: section, exact: true }),
      ).toHaveAttribute("aria-current", "page");
    }
    await nav.getByRole("link", { name: "Dashboards", exact: true }).click();
    await expect(page.getByText("No dashboards yet")).toBeVisible();
    await page.getByRole("link", { name: "Create dashboard" }).click();
    await expect(
      page.getByRole("heading", { name: "Shape your view" }),
    ).toBeVisible();
    await page.getByLabel("Dashboard name").fill(`Review ${extension}`);
    await page
      .getByLabel("Description", { exact: true })
      .fill("Selected generated charts");
    const library = page.getByRole("complementary", {
      name: "Available charts",
    });
    if (testInfo.project.name !== "desktop") {
      const libraryBounds = (await library.boundingBox())!;
      const canvasBounds = (await page
        .locator(".dashboard-stage")
        .boundingBox())!;
      expect(canvasBounds.y).toBeGreaterThanOrEqual(
        libraryBounds.y + libraryBounds.height,
      );
    }
    await library.locator(".library-item").first().hover();
    await library
      .getByRole("button", { name: /^Preview / })
      .first()
      .click();
    await expect(
      page.getByRole("dialog").locator(".js-plotly-plot"),
    ).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(page.getByRole("dialog")).toHaveCount(0);
    if (testInfo.project.name === "desktop") {
      const bounds = await page.getByLabel("Dashboard builder").boundingBox();
      expect(bounds).toEqual({ x: 0, y: 0, width: 1440, height: 1000 });
      await library
        .locator(".library-item-drag")
        .first()
        .dragTo(page.getByLabel("Dashboard canvas"), {
          targetPosition: { x: 25, y: 25 },
        });
    } else {
      await library.getByRole("button", { name: /^Add / }).nth(0).click();
    }
    await library.getByRole("button", { name: /^Add / }).nth(1).click();
    await expect(page.locator(".dashboard-widget")).toHaveCount(2);
    await contained(page);
    await page.getByRole("button", { name: "Save dashboard" }).click();
    await expect(page).toHaveURL(new RegExp(`/dashboards/[a-f0-9-]{36}$`));
    const dashboardId = page.url().split("/").at(-1)!;
    const configUrl = `${api}/dashboards/${dashboardId}`;
    const saved = await (await page.request.get(configUrl)).json();
    expect(saved.widgets).toHaveLength(2);
    expect(saved.version).toBe(1);
    await page.reload();
    await expect(
      page.getByRole("heading", { name: `Review ${extension}`, exact: true }),
    ).toBeVisible();
    await expect(
      page.locator(".dashboard-widget .js-plotly-plot").first(),
    ).toBeVisible();
    await expect(
      page.getByRole("button", { name: /Remove widget/ }),
    ).toHaveCount(0);
    await contained(page);
    if (testInfo.project.name !== "desktop")
      expect(
        await page
          .locator(".dashboard-canvas")
          .evaluate((node) => getComputedStyle(node).display),
      ).toBe("flex");
    await page.screenshot({
      path: testInfo.outputPath(`dashboard-${extension}-view.png`),
      fullPage: true,
    });
    const downloading = page.waitForEvent("download");
    await page.getByRole("button", { name: "Export PDF" }).click();
    const download = await downloading;
    expect(download.suggestedFilename()).toMatch(
      /^dataforge-ai-[A-Za-z0-9_-]+\.pdf$/,
    );
    const pdfPath = testInfo.outputPath(`dashboard-${extension}.pdf`);
    await download.saveAs(pdfPath);
    expect(await download.failure()).toBeNull();
    const pdf = await readFile(pdfPath);
    expect(pdf.subarray(0, 5).toString()).toBe("%PDF-");
    expect(pdf.length).toBeGreaterThan(1000);
    expect(await (await page.request.get(configUrl)).json()).toEqual(saved);
    await expect(page.getByText("Dashboard PDF downloaded.")).toBeVisible();
    await page.getByRole("button", { name: "Edit dashboard" }).click();
    await expect(page.getByRole("button", { name: "Export PDF" })).toHaveCount(
      0,
    );
    // Verify actual pointer dragging and resizing on the desktop grid; mobile/tablet use explicit controls.
    if (testInfo.project.name === "desktop") {
      const drag = page.locator(".dashboard-widget .widget-chart").first();
      await drag.scrollIntoViewIfNeeded();
      let rect = (await drag.boundingBox())!;
      await page.mouse.move(rect.x + rect.width / 2, rect.y + rect.height / 2);
      await page.mouse.down();
      await page.mouse.move(
        rect.x + rect.width / 2,
        rect.y + rect.height / 2 + 4 * 116,
        { steps: 10 },
      );
      await page.mouse.up();
      await expect(page.locator(".dashboard-widget").nth(1)).toHaveCSS(
        "top",
        "476px",
      );
      const resize = page.getByRole("button", {
        name: "Resize widget 1",
        exact: true,
      });
      const originalWidth = (await page
        .locator(".dashboard-widget")
        .first()
        .boundingBox())!.width;
      await resize.scrollIntoViewIfNeeded();
      rect = (await resize.boundingBox())!;
      await page.mouse.move(rect.x + rect.width / 2, rect.y + rect.height / 2);
      await page.mouse.down();
      await page.mouse.move(
        rect.x + rect.width / 2 - 37,
        rect.y + rect.height / 2 - 247,
        { steps: 5 },
      );
      await page.mouse.up();
      await expect(page.locator(".dashboard-widget").first()).toHaveCSS(
        "height",
        "201px",
      );
      const resized = (await page
        .locator(".dashboard-widget")
        .first()
        .boundingBox())!;
      expect(Math.abs(resized.width - (originalWidth - 37))).toBeLessThan(1);
    }
    const first = page.locator(".dashboard-widget").first();
    await first.hover();
    await first.getByRole("button", { name: "Chart options 1" }).click();
    await expect(page.getByRole("dialog")).toHaveCount(0);
    await expect(
      first.getByRole("region", { name: "Chart actions" }),
    ).toBeVisible();
    await first
      .locator("summary")
      .filter({ hasText: "Size and position" })
      .click();
    await first.getByLabel("Height", { exact: true }).fill("6");
    await first.getByRole("button", { name: "Apply layout" }).click();
    await expect(page.locator("#main").getByRole("alert")).toHaveCount(0);
    await page.getByRole("button", { name: "Close chart options" }).click();
    await contained(page);
    await page.screenshot({
      path: testInfo.outputPath(`dashboard-${extension}-edit.png`),
      fullPage: true,
    });
    const unchanged = await (await page.request.get(configUrl)).json();
    expect(unchanged).toEqual(saved);
    await page.getByRole("button", { name: "Save dashboard" }).click();
    await expect(
      page.getByText("Dashboard saved.", { exact: true }),
    ).toBeVisible();
    const updated = await (await page.request.get(configUrl)).json();
    expect(updated.version).toBe(2);
    expect(updated.widgets[0].height).toBe(6);
    await page.reload();
    await expect(page.locator(".dashboard-widget").first()).toHaveCSS(
      "height",
      "680px",
    );
    expect(
      await (await page.request.get(`${api}/visualizations`)).json(),
    ).toEqual(beforeCharts);
    expect(await (await page.request.get(`${api}/profile`)).json()).toEqual(
      beforeProfile,
    );
    await page
      .getByRole("link", { name: "All dashboards", exact: false })
      .click();
    const card = page
      .locator(".dashboard-list-item")
      .filter({ hasText: `Review ${extension}` });
    await card
      .getByRole("button", { name: `Delete Review ${extension}`, exact: true })
      .click();
    await expect(page.getByRole("dialog")).toContainText(`Review ${extension}`);
    await contained(page);
    await page.getByRole("button", { name: "Keep dashboard" }).click();
    await expect(card).toBeVisible();
    await card
      .getByRole("button", { name: `Delete Review ${extension}`, exact: true })
      .click();
    await page
      .getByRole("button", { name: "Delete dashboard", exact: true })
      .click();
    await expect(
      page.getByText(`Review ${extension} was deleted.`),
    ).toBeVisible();
    await expect(page.getByText("No dashboards yet")).toBeVisible();
    expect((await page.request.get(api)).status()).toBe(200);
    expect((await page.request.get(configUrl)).status()).toBe(404);
    await page.request.delete(api);
    expect(errors).toEqual([]);
  });
}
