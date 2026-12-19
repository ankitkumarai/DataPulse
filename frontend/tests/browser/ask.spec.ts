import { expect, test } from "@playwright/test";
import path from "node:path";

test("Ask DataForge-AI missingness, grouped average, chart, clarification and unsupported question", async ({
  page,
}, testInfo) => {
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.goto("/datasets");
  await page
    .getByLabel("Choose CSV or XLSX dataset")
    .setInputFiles(path.resolve(".browser-artifacts/ask.xlsx"));
  await page.getByRole("link", { name: /Open dataset/ }).click();
  await expect(
    page.getByRole("heading", { name: "Dataset overview", exact: true }),
  ).toBeVisible();
  const uid = page.url().split("/").at(-1)!;
  const api = `/api/backend/datasets/${uid}`;
  const before = await (await page.request.get(`${api}/profile`)).json();
  await page
    .getByRole("navigation", { name: "Dataset navigation" })
    .getByRole("link", { name: "Ask DataForge-AI", exact: true })
    .click();
  await expect(
    page.getByRole("heading", { name: "Ask DataForge-AI", exact: true }),
  ).toBeVisible();
  async function ask(question: string) {
    await page.getByLabel("Your question").fill(question);
    await page
      .getByRole("button", { name: "Ask question", exact: true })
      .click();
    await expect(
      page.getByRole("article", { name: "DataForge-AI response" }).last(),
    ).toHaveAttribute("aria-busy", "false");
  }
  await ask("What columns have the most missing values?");
  await expect(page.getByRole("table")).toContainText("missing");
  await page.getByText("View evidence", { exact: true }).last().click();
  await expect(
    page.getByRole("heading", { name: "Evidence", exact: true }),
  ).toBeVisible();
  await ask("What is the average revenue by region?");
  const latest = page
    .getByRole("article", { name: "DataForge-AI response" })
    .last();
  await expect(latest.getByRole("table")).toContainText("West");
  await expect(latest.getByRole("table")).toContainText("509");
  await expect(latest.getByRole("table")).toContainText("8.5");
  await latest.getByText("View evidence", { exact: true }).click();
  await expect(latest.getByText("Valid observations: 20")).toBeVisible();
  await expect(page.getByRole("article", { name: "Your message" })).toHaveCount(
    2,
  );
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth + 1,
    ),
  ).toBe(true);
  await page.screenshot({
    path: testInfo.outputPath("ask-grouped-answer.png"),
    fullPage: true,
  });
  await ask("Show the distribution of revenue");
  await page.locator(".chart-card").scrollIntoViewIfNeeded();
  await expect(page.locator(".js-plotly-plot")).toBeVisible();
  await ask("Show revenue");
  await expect(
    page.getByRole("heading", { name: "Clarify your question" }),
  ).toBeVisible();
  await ask("Predict next month's revenue");
  await expect(
    page.getByRole("heading", { name: "Not supported" }),
  ).toBeVisible();
  await expect(latest.getByRole("table")).toHaveCount(0);
  expect(await (await page.request.get(`${api}/profile`)).json()).toEqual(
    before,
  );
  await page.request.delete(api);
  expect(errors).toEqual([]);
});
