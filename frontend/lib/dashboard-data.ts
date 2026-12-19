"use client";
import useSWR from "swr";
import { dashboardApi } from "./dashboard-api";
export const dashboardsKey = (id: string) => `dataset:${id}:dashboards`;
export const dashboardKey = (id: string, dashboardId: string) =>
  `${dashboardsKey(id)}:${dashboardId}`;
const options = { dedupingInterval: 60_000, shouldRetryOnError: false };
export function useDashboards(id: string) {
  return useSWR(dashboardsKey(id), () => dashboardApi.list(id), options);
}
export function useDashboard(id: string, dashboardId: string) {
  return useSWR(
    dashboardId === "new" ? null : dashboardKey(id, dashboardId),
    () => dashboardApi.get(id, dashboardId),
    options,
  );
}
