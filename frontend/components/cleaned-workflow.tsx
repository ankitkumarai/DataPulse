"use client";

import { useEffect, useRef, useState } from "react";
import { useResource } from "@/lib/data";
import { cleanDataset, fetchCleaned } from "@/lib/cleaned-api";
import { downloadFile } from "@/lib/download";
import { label, number } from "@/lib/format";
import { ApiError } from "@/lib/api";
import { DataTable, ErrorState, Evidence, Loading, Section, Stat } from "./ui";

export function CleanedWorkflow({ id }: { id: string }) {
  const { data, error, mutate } = useResource(id, "cleaned");
  const quality = useResource(id, "quality");
  const [busy, setBusy] = useState<string | null>(null);
  const [failure, setFailure] = useState<Error | null>(null);
  const [message, setMessage] = useState("");
  const pending = useRef<AbortController | null>(null);
  useEffect(() => () => pending.current?.abort(), [id]);
  const refresh = () => {
    setFailure(null);
    void mutate();
  };
  if (error) return <ErrorState error={error} retry={refresh} />;
  if (!data) return <Loading message="Loading cleaning execution status…" />;
  const result = data.status === "completed" ? data.result : null;
  async function execute() {
    if (!data) return;
    const controller = new AbortController();
    pending.current = controller;
    setBusy("clean");
    setFailure(null);
    setMessage("");
    try {
      const execution = await cleanDataset(
        id,
        data.plan_hash,
        controller.signal,
      );
      if (controller.signal.aborted) return;
      await mutate(execution, { revalidate: false });
      setMessage("Dataset cleaned successfully. Both downloads are ready.");
    } catch (cause) {
      if (controller.signal.aborted) return;
      setFailure(
        cause instanceof Error
          ? cause
          : new ApiError(0, "Cleaning failed. Please retry."),
      );
    } finally {
      setBusy(null);
    }
  }
  async function download(format: "csv" | "xlsx") {
    if (!data) return;
    const controller = new AbortController();
    pending.current = controller;
    setBusy(format);
    setFailure(null);
    setMessage("");
    try {
      const file = await fetchCleaned(
        id,
        data.execution_id,
        format,
        controller.signal,
      );
      if (controller.signal.aborted) return;
      downloadFile(file);
      setMessage(`${format === "csv" ? "CSV" : "Excel"} download started.`);
    } catch (cause) {
      if (controller.signal.aborted) return;
      setFailure(
        cause instanceof Error
          ? cause
          : new ApiError(0, "Download failed. Please retry."),
      );
    } finally {
      setBusy(null);
    }
  }
  return (
    <Section
      title="Cleaning overview"
      description="The original dataset is preserved. Downloads contain only automatically approved changes."
    >
      <div className="stats">
        <Stat
          label="Quality before cleaning"
          value={
            quality.data?.overall_score == null
              ? "Not available"
              : `${quality.data.overall_score}/100`
          }
        />
        <Stat
          label="Safe changes found"
          value={number(data.actions_proposed)}
        />
        <Stat
          label="Changes needing review"
          value={number(data.review_actions)}
        />
        <Stat label="Changes skipped" value={number(data.abstained_actions)} />
      </div>
      <p>
        DataForge-AI applies only changes that are safe to automate. Anything
        that needs your review is left unchanged.
      </p>
      {quality.error && (
        <p>
          Quality could not be loaded.{" "}
          <button
            className="button secondary"
            onClick={() => void quality.mutate()}
          >
            Retry quality assessment
          </button>
        </p>
      )}
      {data.status === "failed" && (
        <p role="alert">
          The previous cleaning or export failed. No successful download is
          available. You can retry.
        </p>
      )}
      {data.status === "stale" && (
        <p role="alert">
          The saved result belongs to an older plan. Clean again to prepare
          current downloads.
        </p>
      )}
      <div className="row-actions cleaned-actions">
        <button
          className="button primary"
          disabled={!!busy}
          onClick={() => void execute()}
        >
          {busy === "clean"
            ? "Cleaning and preparing downloads…"
            : "Clean Dataset"}
        </button>
      </div>
      <p role="status" aria-live="polite">
        {busy === "clean"
          ? "Cleaning, validating and preparing files. Please wait."
          : busy
            ? "Preparing your download…"
            : message}
      </p>
      {failure && <ErrorState error={failure} retry={refresh} />}
      {result && (
        <>
          <h3>Clean dataset ready</h3>
          {result.operations_applied === 0 && (
            <p>No automatic cleaning changes were required.</p>
          )}
          <div className="stats">
            <Stat
              label="Original rows"
              value={number(result.original_row_count)}
            />
            <Stat
              label="Cleaned rows"
              value={number(result.cleaned_row_count)}
            />
            <Stat label="Rows removed" value={number(result.rows_removed)} />
            <Stat
              label="Actions actually applied"
              value={number(result.operations_applied)}
            />
          </div>
          <p>
            Columns: {result.original_column_count} →{" "}
            {result.cleaned_column_count}. The cleaned file passed validation.
            Changes that needed review or could not be applied safely were
            skipped.
          </p>
          <div className="row-actions cleaned-actions cleaned-download-actions">
            <button
              className="button secondary"
              disabled={!!busy}
              onClick={() => void download("csv")}
            >
              Download cleaned CSV
            </button>
            <button
              className="button secondary"
              disabled={!!busy}
              onClick={() => void download("xlsx")}
            >
              Download cleaned Excel
            </button>
          </div>
          <DataTable
            caption="Automatically applied changes"
            headers={[
              "Action",
              "Column",
              "Rows affected",
              "Cells changed",
              "Rows removed",
            ]}
          >
            {result.audit_log.map((audit) => (
              <tr key={audit.operation_id}>
                <td>{label(audit.operation_type)}</td>
                <td>{audit.column_name ?? "Dataset-wide"}</td>
                <td>{number(audit.rows_affected)}</td>
                <td>{number(audit.cells_changed)}</td>
                <td>{number(audit.rows_removed)}</td>
              </tr>
            ))}
          </DataTable>
          <Evidence title="Technical cleaning details" value={data} />
        </>
      )}
      {data.warnings.map((warning) => (
        <p className="muted" key={warning}>
          {warning}
        </p>
      ))}
    </Section>
  );
}
