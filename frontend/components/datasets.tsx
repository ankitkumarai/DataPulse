"use client";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { ArrowUpRight, FileSpreadsheet, Search, Trash2 } from "lucide-react";
import { useSWRConfig } from "swr";
import { api } from "@/lib/api";
import { useDatasets } from "@/lib/data";
import { bytes, date, number } from "@/lib/format";
import type { Dataset } from "@/types/api";
import { Badge, DataTable, Empty, ErrorState, Loading } from "./ui";

function DeleteDialog({
  dataset,
  close,
  deleted,
}: {
  dataset: Dataset;
  close: () => void;
  deleted: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const { mutate } = useSWRConfig();
  useEffect(() => {
    const element = dialog.current;
    element?.showModal();
    return () => element?.close();
  }, []);
  async function confirm() {
    setBusy(true);
    setError(null);
    try {
      await api.delete(dataset.dataset_id);
      await mutate(
        (key) =>
          typeof key === "string" &&
          key.startsWith(`dataset:${dataset.dataset_id}:`),
        undefined,
        { revalidate: false },
      );
      await mutate("datasets");
      deleted();
    } catch (failure) {
      setError(failure);
      setBusy(false);
    }
  }
  return (
    <dialog
      ref={dialog}
      aria-labelledby="delete-title"
      onCancel={(event) => {
        event.preventDefault();
        if (!busy) close();
      }}
      className="dialog"
    >
      <h2 id="delete-title">Delete this dataset?</h2>
      <p>
        <strong>{dataset.original_filename}</strong>
      </p>
      <p className="muted">
        This removes the uploaded file and its dataset entry. This action cannot
        be undone.
      </p>
      {error != null && <ErrorState error={error} />}
      <div className="dialog-actions">
        <button
          className="button secondary"
          onClick={close}
          disabled={busy}
          autoFocus
        >
          Keep dataset
        </button>
        <button
          className="button danger"
          disabled={busy}
          onClick={() => void confirm()}
        >
          {busy ? "Deleting…" : "Delete dataset"}
        </button>
      </div>
    </dialog>
  );
}
export function DatasetList({ recent = false }: { recent?: boolean }) {
  const { data, error, isLoading, mutate } = useDatasets();
  const [search, setSearch] = useState("");
  const [pending, setPending] = useState<Dataset | null>(null);
  const [message, setMessage] = useState("");
  if (isLoading) return <Loading message="Loading your datasets…" />;
  if (error) return <ErrorState error={error} retry={() => void mutate()} />;
  if (!data?.length)
    return (
      <>
        {message && (
          <p className="notice success" role="status">
            {message}
          </p>
        )}
        <Empty title="Your workspace starts here">
          Upload a CSV or XLSX file to explore its structure, quality, and
          insights.
        </Empty>
      </>
    );
  const ordered = [...data].sort((a, b) =>
    b.created_at.localeCompare(a.created_at),
  );
  const items = recent
    ? ordered.slice(0, 5)
    : ordered.filter((item) =>
        item.original_filename.toLowerCase().includes(search.toLowerCase()),
      );
  return (
    <>
      {!recent && (
        <label className="search">
          <Search size={17} />
          <span className="sr-only">Search dataset names</span>
          <input
            value={search}
            onChange={(event) => setSearch(event.target.value)}
            placeholder="Search dataset names…"
          />
          <span aria-hidden="true">{data.length} datasets</span>
        </label>
      )}
      {message && (
        <p className="notice success" role="status">
          {message}
        </p>
      )}
      {items.length ? (
        <DataTable
          caption="Uploaded datasets"
          headers={["Dataset", "Rows", "Columns", "Added", "Status", "Actions"]}
        >
          {items.map((item) => (
            <tr key={item.dataset_id}>
              <td>
                <Link
                  href={`/datasets/${item.dataset_id}`}
                  className="file-name"
                >
                  <span className="file-icon">
                    <FileSpreadsheet size={20} />
                  </span>
                  <span>
                    <strong>{item.original_filename}</strong>
                    <small>
                      {item.file_extension.replace(".", "").toUpperCase()} ·{" "}
                      {bytes(item.file_size_bytes)}
                    </small>
                    <small className="dataset-id">{item.dataset_id}</small>
                  </span>
                </Link>
              </td>
              <td className="numeric">{number(item.row_count)}</td>
              <td className="numeric">{number(item.column_count)}</td>
              <td>{date(item.created_at)}</td>
              <td>
                <Badge tone="success">Uploaded</Badge>
              </td>
              <td>
                <div className="row-actions">
                  <Link
                    aria-label={`Open ${item.original_filename}`}
                    className="icon-button"
                    href={`/datasets/${item.dataset_id}`}
                  >
                    <ArrowUpRight size={18} />
                  </Link>
                  <button
                    aria-label={`Delete ${item.original_filename}`}
                    className="icon-button"
                    onClick={() => setPending(item)}
                  >
                    <Trash2 size={16} />
                  </button>
                </div>
              </td>
            </tr>
          ))}
        </DataTable>
      ) : (
        <Empty title="No matching datasets">
          Try a different filename. This search only filters dataset names.
        </Empty>
      )}
      {pending && (
        <DeleteDialog
          dataset={pending}
          close={() => setPending(null)}
          deleted={() => {
            setMessage(`${pending.original_filename} was deleted.`);
            setPending(null);
          }}
        />
      )}
    </>
  );
}
