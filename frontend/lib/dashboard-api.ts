import Ajv from "ajv/dist/2020";
import addFormats from "ajv-formats";
import schema from "@/types/openapi.json";
import { ApiError, datasetPath, request } from "./api";
import type {
  Dashboard,
  DashboardCollection,
  DashboardCreate,
  DashboardUpdate,
} from "@/types/api";

const ajv = new Ajv({ strict: false });
addFormats(ajv);
ajv.addSchema({
  $id: "dashboards",
  $defs: JSON.parse(
    JSON.stringify(schema.components.schemas).replaceAll(
      "#/components/schemas/",
      "#/$defs/",
    ),
  ),
});
type Models = {
  Dashboard: Dashboard;
  DashboardCollection: DashboardCollection;
};
function validate<K extends keyof Models>(name: K, value: unknown): Models[K] {
  if (!ajv.getSchema(`dashboards#/$defs/${name}`)?.(value))
    throw new ApiError(
      502,
      "The dashboard response could not be read. Check server compatibility and retry.",
    );
  return value as Models[K];
}
function path(datasetId: string, dashboardId?: string) {
  if (dashboardId) datasetPath(dashboardId);
  return `${datasetPath(datasetId)}/dashboards${dashboardId ? `/${dashboardId}` : ""}`;
}
async function send(
  datasetId: string,
  dashboardId?: string,
  method = "GET",
  body?: DashboardCreate | DashboardUpdate,
) {
  try {
    return await request(path(datasetId, dashboardId), method, body);
  } catch (error) {
    if (!(error instanceof ApiError)) throw error;
    const messages: Record<number, string> = {
      404: "This dataset, dashboard, or selected chart is no longer available. Reopen the dashboard list to check.",
      409: "This dashboard changed in another session. Your draft is preserved. Cancel editing and reopen the latest version before saving again.",
      413: "This dashboard configuration exceeds the request limit. Reduce its size and retry.",
      422: "This dashboard could not be saved. Check its name, chart references, widget limits, and non-overlapping layout.",
    };
    throw new ApiError(error.status, messages[error.status] ?? error.message);
  }
}
function owned(value: Dashboard, datasetId: string, dashboardId?: string) {
  if (
    value.dataset_id !== datasetId ||
    (dashboardId && value.dashboard_id !== dashboardId)
  )
    throw new ApiError(
      502,
      "The server returned a different dashboard. Please retry.",
    );
  return value;
}
export const dashboardApi = {
  async list(datasetId: string) {
    const result = validate("DashboardCollection", await send(datasetId));
    if (result.dataset_id !== datasetId)
      throw new ApiError(502, "The server returned a different dataset.");
    result.dashboards.forEach((item) => owned(item, datasetId));
    return result;
  },
  async get(datasetId: string, dashboardId: string) {
    return owned(
      validate("Dashboard", await send(datasetId, dashboardId)),
      datasetId,
      dashboardId,
    );
  },
  async create(datasetId: string, body: DashboardCreate) {
    return owned(
      validate("Dashboard", await send(datasetId, undefined, "POST", body)),
      datasetId,
    );
  },
  async update(datasetId: string, dashboardId: string, body: DashboardUpdate) {
    return owned(
      validate("Dashboard", await send(datasetId, dashboardId, "PUT", body)),
      datasetId,
      dashboardId,
    );
  },
  async delete(datasetId: string, dashboardId: string) {
    await send(datasetId, dashboardId, "DELETE");
  },
};
