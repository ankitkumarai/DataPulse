import { expect, test } from "@playwright/test";
import path from "node:path";

for (const extension of ["csv", "xlsx"]) {
  test(`${extension} upload, approved cleaning, both downloads and deletion`, async ({
    page,
  }, testInfo) => {
    const errors: string[] = [];
    page.on("pageerror", (error) => errors.push(error.message));
    await page.goto("/");
    await page
      .getByLabel("Choose CSV or XLSX dataset")
      .setInputFiles(path.resolve(`.browser-artifacts/cleaning.${extension}`));
    await page
      .getByRole("link", { name: "Open dataset", exact: false })
      .click();
    await expect(
      page.getByRole("heading", { name: "Dataset overview", exact: true }),
    ).toBeVisible();
    const id = page.url().split("/").at(-1)!;
    const api = `/api/backend/datasets/${id}`;
    const before = await (await page.request.get(`${api}/profile`)).json();
    try {
      await page
        .getByRole("navigation", { name: "Dataset navigation" })
        .getByRole("link", { name: "Cleaning", exact: true })
        .click();
      await page
        .getByRole("button", { name: "Clean Dataset", exact: true })
        .click();
      await expect(
        page.getByRole("heading", { name: "Clean dataset ready" }),
      ).toBeVisible();
      await expect(page.getByText("Cleaned rows").locator("..")).toContainText(
        "100",
      );
      expect(
        await page.evaluate(
          () => document.documentElement.scrollWidth <= innerWidth + 1,
        ),
      ).toBe(true);
      for (const format of ["csv", "xlsx"]) {
        const waiting = page.waitForEvent("download");
        await page
          .getByRole("button", {
            name:
              format === "csv"
                ? "Download cleaned CSV"
                : "Download cleaned Excel",
          })
          .click();
        const download = await waiting;
        expect(download.suggestedFilename()).toBe(`cleaning_cleaned.${format}`);
        await download.saveAs(testInfo.outputPath(`cleaned.${format}`));
        expect(await download.failure()).toBeNull();
      }
      await page.reload();
      await expect(
        page.getByRole("heading", { name: "Clean dataset ready" }),
      ).toBeVisible();
      await page.screenshot({
        path: testInfo.outputPath("cleaned-ready.png"),
        fullPage: true,
      });
      expect(await (await page.request.get(`${api}/profile`)).json()).toEqual(
        before,
      );
      expect(errors).toEqual([]);
    } finally {
      expect((await page.request.delete(api)).status()).toBe(204);
    }
  });
}
