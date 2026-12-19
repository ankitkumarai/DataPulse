import { expect, it, vi } from "vitest";
import { askDataset, validateAnswer } from "@/lib/ask-api";
import { answer } from "./ask-fixtures";
const uid = answer.dataset_id;
function reply(value: unknown, status = 200) {
  vi.stubGlobal(
    "fetch",
    vi.fn().mockResolvedValue(new Response(JSON.stringify(value), { status })),
  );
}
it("sends a scoped question-only request and validates evidence", async () => {
  reply(answer);
  expect(await askDataset(uid, " Average revenue ")).toEqual(answer);
  expect(fetch).toHaveBeenCalledWith(
    `/api/backend/datasets/${uid}/ask`,
    expect.objectContaining({
      method: "POST",
      body: JSON.stringify({ question: "Average revenue" }),
      cache: "no-store",
    }),
  );
});
it.each([
  {},
  { ...answer, code: "malicious" },
  { ...answer, dataset_id: "wrong" },
  { ...answer, evidence: [] },
  { ...answer, intent: null },
  { ...answer, answer_type: "chart" },
  { ...answer, evidence: [{ ...answer.evidence[0], dataset_id: "wrong" }] },
  { ...answer, table: { columns: ["one"], rows: [[1, 2]] } },
])("rejects invalid, foreign or ungrounded responses", (value) => {
  expect(() => validateAnswer(value, uid)).toThrow();
});
it.each([404, 413, 422, 429, 500])(
  "handles safe %i API errors",
  async (status) => {
    reply({ detail: "private provider stack" }, status);
    await expect(askDataset(uid, "q")).rejects.toMatchObject({ status });
    reply({ detail: "private provider stack" }, status);
    await expect(askDataset(uid, "q")).rejects.not.toHaveProperty(
      "message",
      "private provider stack",
    );
  },
);
it.each(["", " ", "x".repeat(1001)])(
  "rejects invalid questions locally",
  async (question) => {
    reply(answer);
    await expect(askDataset(uid, question)).rejects.toMatchObject({
      status: 422,
    });
    expect(fetch).not.toHaveBeenCalled();
  },
);
it("bounds streamed responses", async () => {
  reply("x".repeat(1048577));
  await expect(askDataset(uid, "q")).rejects.toThrow("size limit");
});
it("handles cancellation and network failures", async () => {
  vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new Error("private")));
  await expect(askDataset(uid, "q")).rejects.toMatchObject({ status: 0 });
  const controller = new AbortController();
  controller.abort();
  await expect(askDataset(uid, "q", controller.signal)).rejects.toMatchObject({
    status: 408,
  });
});

it("accepts subgroup rates and comparison tables from the expanded API", () => {
  const result = {
    ...answer,
    answer_type: "table",
    intent: {
      operation: "comparison",
      mode: "group_rate",
      group_by: "Gender",
      measure: null,
      event_column: "Purchased",
      event_value: "Yes",
      other_value: "No",
      conditions: [],
      numeric_conditions: [],
      groups: ["Female", "Male"],
      direction: "highest",
    },
    values: { difference_percentage_points: 25 },
    table: {
      columns: ["Gender", "matching_count", "denominator", "percentage"],
      rows: [
        ["Female", 3, 4, 75],
        ["Male", 2, 4, 50],
      ],
    },
  };
  expect(validateAnswer(result, uid)).toEqual(result);
});
