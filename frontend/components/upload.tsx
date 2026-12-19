"use client";
import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { CheckCircle2, UploadCloud, X } from "lucide-react";
import { useSWRConfig } from "swr";
import { ApiError, upload } from "@/lib/api";
import type { Dataset } from "@/types/api";
import { ErrorState } from "./ui";

export function Upload() {
  const [file, setFile] = useState<File | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const [progress, setProgress] = useState<number | null>(null);
  const [success, setSuccess] = useState<Dataset | null>(null);
  const [dragging, setDragging] = useState(false);
  const active = useRef<{ abort: () => void } | null>(null);
  const input = useRef<HTMLInputElement>(null);
  const { mutate } = useSWRConfig();
  useEffect(() => () => active.current?.abort(), []);
  function select(candidate?: File) {
    if (busy || !candidate) return;
    setError(null);
    setSuccess(null);
    setFile(null);
    if (!/\.(csv|xlsx)$/i.test(candidate.name)) {
      setError(
        new ApiError(
          400,
          "Choose a CSV or XLSX file. Other file types are not supported.",
        ),
      );
      return;
    }
    if (!candidate.size) {
      setError(
        new ApiError(
          400,
          "This file is empty. Choose a file containing a header and data.",
        ),
      );
      return;
    }
    setFile(candidate);
    void submit(candidate);
  }
  async function submit(candidate = file) {
    if (!candidate || active.current) return;
    setBusy(true);
    setError(null);
    setProgress(null);
    try {
      const task = upload(candidate, setProgress);
      active.current = task;
      const dataset = await task.promise;
      setSuccess(dataset);
      setFile(null);
      await mutate("datasets");
    } catch (failure) {
      setError(failure);
    } finally {
      active.current = null;
      setBusy(false);
    }
  }
  return (
    <section id="upload" className="upload-panel" aria-label="Upload dataset">
      <div className="section-heading">
        <h2>Start with your data</h2>
        <p className="muted">One file. A clearer picture.</p>
      </div>
      <button
        type="button"
        aria-label="Choose a dataset to upload"
        disabled={busy}
        onClick={() => input.current?.click()}
        className={`dropzone ${dragging ? "dragging" : ""}`}
        onDragOver={(event) => {
          event.preventDefault();
          if (!busy) setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={(event) => {
          event.preventDefault();
          setDragging(false);
          if (busy) return;
          if (event.dataTransfer.files.length > 1)
            setError(new ApiError(400, "Upload one dataset at a time."));
          else select(event.dataTransfer.files[0]);
        }}
      >
        <UploadCloud size={32} strokeWidth={1.4} />
        <span className="dropzone-title">Drop your dataset here</span>
        <span className="dropzone-description">
          or <span className="text-button">browse files</span> from your
          computer
        </span>
        <span className="muted small">
          CSV or Excel (.xlsx) · One file at a time
        </span>
      </button>
      <input
        ref={input}
        id="dataset-file"
        tabIndex={-1}
        aria-label="Choose CSV or XLSX dataset"
        className="sr-only"
        type="file"
        accept=".csv,.xlsx"
        disabled={busy}
        onChange={(event) => {
          select(event.target.files?.[0]);
          event.target.value = "";
        }}
      />
      {busy && (
        <div className="upload-progress" role="status" aria-live="polite">
          <progress
            max={100}
            value={progress ?? undefined}
            aria-label="File transfer progress"
          />
          <span>
            {progress === 100
              ? "File transferred. Waiting for server validation…"
              : progress === null
                ? "Uploading dataset…"
                : `Uploading dataset… ${progress}%`}
          </span>
        </div>
      )}
      {error != null && (
        <ErrorState
          error={error}
          retry={file && !busy ? () => void submit() : undefined}
        />
      )}
      {success && (
        <div className="notice success" role="status">
          <CheckCircle2 size={20} />
          <div>
            <strong>Dataset uploaded</strong>
            <p>{success.original_filename} is ready to explore.</p>
            <Link
              className="text-button"
              href={`/datasets/${success.dataset_id}`}
            >
              Open dataset →
            </Link>
          </div>
          <button
            type="button"
            className="icon-button upload-success-close"
            aria-label="Dismiss uploaded dataset"
            onClick={() => {
              setSuccess(null);
              setFile(null);
              setProgress(null);
              input.current?.focus();
            }}
          >
            <X size={18} aria-hidden="true" />
          </button>
        </div>
      )}
    </section>
  );
}
