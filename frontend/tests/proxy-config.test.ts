import { afterEach, describe, expect, it, vi } from "vitest";

afterEach(() => {
  vi.unstubAllEnvs();
  vi.resetModules();
});

describe("backend proxy configuration", () => {
  it.each([
    [undefined, "http://127.0.0.1:8000"],
    ["", "http://127.0.0.1:8000"],
    ["http://127.0.0.1:8020/", "http://127.0.0.1:8020"],
  ])("routes requests with API_BASE_URL=%s", async (value, destination) => {
    vi.stubEnv("API_BASE_URL", value);
    vi.resetModules();
    const { default: config } = await import("../next.config");
    expect(await config.rewrites?.()).toEqual([
      {
        source: "/api/backend/:path*",
        destination: `${destination}/:path*`,
      },
    ]);
  });
});
