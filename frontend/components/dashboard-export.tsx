"use client";
import { useEffect, useRef, useState } from "react";
import { downloadPdf, exportDashboardPdf } from "@/lib/export-api";
import type { PdfDownload } from "@/lib/export-api";
import { ErrorState } from "./ui";
export function DashboardExport({
  datasetId,
  dashboardId,
  version,
  capture,
}: {
  datasetId: string;
  dashboardId: string;
  version: number;
  capture?: (signal: AbortSignal) => Promise<PdfDownload>;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [saved, setSaved] = useState(false);
  const active = useRef<AbortController | null>(null);
  useEffect(() => () => active.current?.abort(), []);
  async function start() {
    if (active.current) return;
    const controller = new AbortController();
    active.current = controller;
    setBusy(true);
    setError(null);
    setSaved(false);
    try {
      const result = capture
        ? await capture(controller.signal)
        : await exportDashboardPdf(
            datasetId,
            dashboardId,
            version,
            controller.signal,
          );
      if (!controller.signal.aborted) {
        downloadPdf(result);
        setSaved(true);
      }
    } catch (failure) {
      if (!controller.signal.aborted) setError(failure);
    } finally {
      active.current = null;
      if (!controller.signal.aborted) setBusy(false);
    }
  }
  return (
    <div className="dashboard-export">
      <button
        className="button secondary"
        disabled={busy}
        aria-busy={busy}
        onClick={() => void start()}
      >
        {busy ? "Generating PDF…" : "Export PDF"}
      </button>
      {busy && (
        <span className="small muted" role="status">
          Generating saved dashboard PDF…
        </span>
      )}
      {saved && (
        <span className="small" role="status">
          Dashboard PDF downloaded.
        </span>
      )}
      {error != null && <ErrorState error={error} retry={() => void start()} />}
    </div>
  );
}
