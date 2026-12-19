import { describe, expect, it, vi } from "vitest";
import { dashboardApi } from "@/lib/dashboard-api";
import { dashboard, dashboardCollection } from "./dashboard-fixtures";
const id = dashboard.dataset_id,
  uid = dashboard.dashboard_id;
function reply(value: unknown, status = 200) {
  return vi.stubGlobal(
    "fetch",
    vi.fn().mockImplementation(
      async () =>
        new Response(status === 204 ? null : JSON.stringify(value), {
          status,
        }),
    ),
  );
}
describe("dashboard API", () => {
  it("uses scoped typed CRUD requests and JSON bodies", async () => {
    reply(dashboardCollection);
    expect(await dashboardApi.list(id)).toEqual(dashboardCollection);
    reply(dashboard);
    expect(await dashboardApi.get(id, uid)).toEqual(dashboard);
    expect(fetch).toHaveBeenCalledWith(
      `/api/backend/datasets/${id}/dashboards/${uid}`,
      expect.objectContaining({ method: "GET" }),
    );
    const config = { name: "New", description: "", widgets: [] };
    await dashboardApi.create(id, config);
    expect(fetch).toHaveBeenLastCalledWith(
      `/api/backend/datasets/${id}/dashboards`,
      expect.objectContaining({ method: "POST", body: JSON.stringify(config) }),
    );
    await dashboardApi.update(id, uid, { ...config, version: 1 });
    expect(fetch).toHaveBeenLastCalledWith(
      expect.any(String),
      expect.objectContaining({
        method: "PUT",
        body: JSON.stringify({ ...config, version: 1 }),
      }),
    );
    reply(null, 204);
    await dashboardApi.delete(id, uid);
    expect(fetch).toHaveBeenCalledWith(
      expect.any(String),
      expect.objectContaining({ method: "DELETE" }),
    );
  });
  it.each([400, 404, 409, 413, 422, 500])(
    "handles safe %i failures",
    async (status) => {
      reply({ detail: "private stack secret" }, status);
      await expect(dashboardApi.get(id, uid)).rejects.toMatchObject({ status });
      await expect(
        dashboardApi.create(id, { name: "New", description: "", widgets: [] }),
      ).rejects.not.toHaveProperty("message", "private stack secret");
    },
  );
  it("rejects network failures", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new Error("private")));
    await expect(dashboardApi.list(id)).rejects.toMatchObject({ status: 0 });
  });
  it("rejects mismatched ownership, identities, malformed responses and extra configuration", async () => {
    for (const value of [
      {},
      { ...dashboard, dataset_id: uid },
      { ...dashboard, dashboard_id: id },
      { ...dashboard, widgets: [{ ...dashboard.widgets[0], x: -1 }] },
      { ...dashboard, code: "alert(1)" },
    ]) {
      reply(value);
      await expect(dashboardApi.get(id, uid)).rejects.toMatchObject({
        status: 502,
      });
    }
    reply({
      ...dashboardCollection,
      dashboards: [{ ...dashboard, dataset_id: uid }],
    });
    await expect(dashboardApi.list(id)).rejects.toMatchObject({ status: 502 });
  });
  it("rejects arbitrary IDs before making requests", async () => {
    reply(dashboard);
    await expect(dashboardApi.get(id, "../other")).rejects.toMatchObject({
      status: 404,
    });
    expect(fetch).not.toHaveBeenCalled();
  });
});
