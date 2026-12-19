"use client";
import useSWR from "swr";
import { api, ApiError } from "./api";
import type { ResourceMap } from "@/types/api";

export const resourceKey = (id: string, kind: keyof ResourceMap) =>
  `dataset:${id}:${kind}`;
const options = {
  dedupingInterval: 60_000,
  focusThrottleInterval: 60_000,
  shouldRetryOnError: false,
  keepPreviousData: false,
};
export function useDatasets() {
  return useSWR("datasets", api.list, options);
}
export function useResource<K extends keyof ResourceMap>(id: string, kind: K) {
  return useSWR<ResourceMap[K], ApiError>(
    resourceKey(id, kind),
    () => api.get(id, kind),
    options,
  );
}
