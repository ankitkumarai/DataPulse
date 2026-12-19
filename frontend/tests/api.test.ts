import { describe, expect, it, vi } from "vitest";
import {
  api,
  ApiError,
  datasetPath,
  request,
  validateResponse,
} from "@/lib/api";
import { dataset, preview, profile, report } from "./fixtures";

describe("typed API boundary", () => {
  it.each([400, 404, 413, 422, 500])(
    "handles HTTP %s without leaking exceptions",
    async (status) => {
      vi.stubGlobal(
        "fetch",
        vi.fn().mockResolvedValue({
          ok: false,
          status,
          json: () => ({ detail: "C:/private/api-secret Traceback" }),
        }),
      );
      try {
        await api.list();
        throw new Error("Expected error");
      } catch (error) {
        expect(error).toBeInstanceOf(ApiError);
        expect(String(error)).not.toMatch(/Traceback|api-secret|private/);
      }
    },
  );
  it("handles network failures", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockRejectedValue(new TypeError("network secret")),
    );
    await expect(api.list()).rejects.toThrow("Cannot reach DataForge-AI");
  });
  it("handles malformed JSON", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        status: 200,
        json: () => Promise.reject(new Error("stack trace")),
      }),
    );
    await expect(api.list()).rejects.toThrow("unreadable response");
  });
  it("handles timeout", async () => {
    vi.useFakeTimers();
    vi.stubGlobal(
      "fetch",
      vi.fn(
        (_url, options: RequestInit) =>
          new Promise((_resolve, reject) => {
            options.signal?.addEventListener("abort", () =>
              reject(new Error("aborted")),
            );
          }),
      ),
    );
    const result = expect(request("/datasets")).rejects.toThrow(
      "took too long",
    );
    await vi.advanceTimersByTimeAsync(60_000);
    await result;
  });
  it("validates list metadata", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        status: 200,
        json: async () => [dataset],
      }),
    );
    expect(await api.list()).toEqual([dataset]);
  });
  it("rejects malformed list entries", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        status: 200,
        json: async () => [{ original_filename: "bad" }],
      }),
    );
    await expect(api.list()).rejects.toThrow("unexpected response");
  });
  it("rejects non-list responses", async () => {
    vi.stubGlobal(
      "fetch",
      vi
        .fn()
        .mockResolvedValue({ ok: true, status: 200, json: async () => ({}) }),
    );
    await expect(api.list()).rejects.toThrow("could not be read");
  });
  it.each(["../../secret", "https://evil.test", "bad?path=1", "", "report"])(
    "rejects invalid dataset path %s",
    (value) => expect(() => datasetPath(value)).toThrow(ApiError),
  );
  it("uses only existing endpoint paths", () => {
    expect(datasetPath(dataset.dataset_id, "quality")).toBe(
      `/datasets/${dataset.dataset_id}/quality`,
    );
    expect(datasetPath(dataset.dataset_id, "preview")).toBe(
      `/datasets/${dataset.dataset_id}/preview`,
    );
  });
  it("validates complete backend fixtures", () => {
    expect(validateResponse("report", report)).toEqual(report);
    expect(validateResponse("profile", profile)).toEqual(profile);
    expect(validateResponse("preview", preview)).toEqual(preview);
  });
  it("rejects malformed nested analytical data", () => {
    const altered = structuredClone(report);
    if (altered.quality)
      Object.assign(altered.quality, { dimensions: [{ score: "fake" }] });
    expect(() => validateResponse("report", altered)).toThrow(ApiError);
  });
  it("rejects dataset mismatch", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        status: 200,
        json: async () => ({
          ...dataset,
          dataset_id: "11111111-1111-1111-1111-111111111111",
        }),
      }),
    );
    await expect(api.get(dataset.dataset_id, "dataset")).rejects.toThrow(
      "different dataset",
    );
  });
  it("deletes through the existing endpoint", async () => {
    const fetcher = vi.fn().mockResolvedValue({ ok: true, status: 204 });
    vi.stubGlobal("fetch", fetcher);
    await api.delete(dataset.dataset_id);
    expect(fetcher).toHaveBeenCalledWith(
      expect.stringContaining(`/datasets/${dataset.dataset_id}`),
      expect.objectContaining({ method: "DELETE" }),
    );
  });
});
