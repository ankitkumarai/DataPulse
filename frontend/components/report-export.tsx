"use client";

import { useEffect, useRef, useState } from "react";
import { Download } from "lucide-react";
import {
  downloadPdf,
  exportFullReportPdf,
  type PdfDownload,
} from "@/lib/export-api";
import { ErrorState } from "./ui";

export function ReportExport({ datasetId }: { datasetId: string }) {
  const [busy, setBusy] = useState(false);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const active = useRef<AbortController | null>(null);
  useEffect(() => () => active.current?.abort(), []);

  async function start() {
    if (active.current) return;
    const controller = new AbortController();
    active.current = controller;
    setBusy(true);
    setSaved(false);
    setError(null);
    try {
      const file: PdfDownload = await exportFullReportPdf(
        datasetId,
        controller.signal,
      );
      if (!controller.signal.aborted) {
        downloadPdf(file);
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
    <div className="report-export">
      <button
        className="button primary"
        disabled={busy}
        aria-busy={busy}
        onClick={() => void start()}
      >
        <Download size={16} aria-hidden="true" />
        {busy ? "Preparing Full Report…" : "Download Full Report"}
      </button>
      {busy && (
        <span className="small muted" role="status">
          Building the complete report PDF…
        </span>
      )}
      {saved && (
        <span className="small" role="status">
          Full report downloaded.
        </span>
      )}
      {error != null && <ErrorState error={error} retry={() => void start()} />}
    </div>
  );
}
