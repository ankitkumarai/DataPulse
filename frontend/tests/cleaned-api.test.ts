import { Blob as NodeBlob } from "node:buffer";
import { expect, it, vi } from "vitest";
import { cleanDataset, fetchCleaned } from "@/lib/cleaned-api";
import fixture from "../../docs/cleaned-export-example.json";

function reply(
  body: string,
  contentType = "application/json",
  status = 200,
  headers: Record<string, string> = {},
) {
  vi.stubGlobal("Blob", NodeBlob);
  vi.stubGlobal(
    "fetch",
    vi.fn().mockResolvedValue(
      new Response(body, {
        status,
        headers: { "content-type": contentType, ...headers },
      }),
    ),
  );
}
const execute = () => cleanDataset(fixture.dataset_id, fixture.plan_hash);
const download = () =>
  fetchCleaned(fixture.dataset_id, fixture.execution_id, "csv");

it("submits only the current plan fingerprint and validates the execution contract", async () => {
  reply(JSON.stringify(fixture));
  expect(await execute()).toEqual(fixture);
  expect(fetch).toHaveBeenCalledWith(
    expect.stringContaining(`/datasets/${fixture.dataset_id}/cleaned`),
    expect.objectContaining({
      method: "POST",
      body: JSON.stringify({ expected_plan_hash: fixture.plan_hash }),
    }),
  );
});

it.each([
  { status: "failed" },
  { plan_hash: "0".repeat(64) },
  { dataset_id: "00000000-0000-0000-0000-000000000000" },
  { result: null },
  { artifacts: [] },
])("rejects incomplete or unrelated execution replies", async (change) => {
  reply(JSON.stringify({ ...fixture, ...change }));
  await expect(execute()).rejects.toMatchObject({ status: 502 });
});

it.each([404, 409, 413, 422, 429, 500])(
  "keeps %i errors safe",
  async (status) => {
    reply("private path or secret", "text/plain", status);
    await expect(execute()).rejects.toMatchObject({ status });
    reply("private path or secret", "text/plain", status);
    await expect(download()).rejects.not.toHaveProperty(
      "message",
      "private path or secret",
    );
  },
);

it("preserves CSV bytes and sanitizes an unsafe disposition", async () => {
  reply("a,b\n001,café\n", "text/csv; charset=utf-8", 200, {
    "content-disposition": 'attachment; filename="../../secret.csv"',
  });
  const file = await download();
  expect(file.filename).toBe("dataset_cleaned.csv");
  expect(await file.blob.text()).toBe("a,b\n001,café\n");
  expect(fetch).toHaveBeenCalledWith(
    expect.stringContaining(`?format=csv&execution_id=${fixture.execution_id}`),
    expect.objectContaining({ cache: "no-store" }),
  );
});

it("accepts safe filenames and Excel MIME", async () => {
  reply(
    "PK bytes",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    200,
    { "content-disposition": 'attachment; filename="sample_cleaned.xlsx"' },
  );
  expect(
    (await fetchCleaned(fixture.dataset_id, fixture.execution_id, "xlsx"))
      .filename,
  ).toBe("sample_cleaned.xlsx");
});

it.each([
  ["a,b", "text/html", {}, 502],
  ["a,b", "text/csv", { "content-length": "20971521" }, 413],
  ["", "text/csv", {}, 502],
  ["x".repeat(20 * 1024 * 1024 + 1), "text/csv", {}, 413],
] as const)(
  "rejects invalid or oversized downloads %#",
  async (body, mime, headers, status) => {
    reply(body, mime, 200, headers);
    await expect(download()).rejects.toMatchObject({ status });
  },
);

it("rejects invalid identities and plans before fetching", async () => {
  reply("unused");
  await expect(cleanDataset("../secret", fixture.plan_hash)).rejects.toThrow();
  await expect(cleanDataset(fixture.dataset_id, "old")).rejects.toThrow();
  await expect(
    fetchCleaned(fixture.dataset_id, "../secret", "csv"),
  ).rejects.toThrow();
  expect(fetch).not.toHaveBeenCalled();
});
