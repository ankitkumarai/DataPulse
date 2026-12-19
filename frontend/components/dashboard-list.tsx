"use client";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { useSWRConfig } from "swr";
import { dashboardApi } from "@/lib/dashboard-api";
import { dashboardKey, useDashboards } from "@/lib/dashboard-data";
import { date } from "@/lib/format";
import type { Dashboard } from "@/types/api";
import { Badge, Empty, ErrorState, Loading, PageTitle } from "./ui";

function DeleteDashboard({
  dashboard,
  close,
  deleted,
}: {
  dashboard: Dashboard;
  close: () => void;
  deleted: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const { mutate } = useSWRConfig();
  useEffect(() => {
    const node = dialog.current;
    node?.showModal();
    return () => node?.close();
  }, []);
  async function remove() {
    setBusy(true);
    setError(null);
    try {
      await dashboardApi.delete(dashboard.dataset_id, dashboard.dashboard_id);
      await mutate(
        dashboardKey(dashboard.dataset_id, dashboard.dashboard_id),
        undefined,
        { revalidate: false },
      );
      deleted();
    } catch (failure) {
      setError(failure);
      setBusy(false);
    }
  }
  return (
    <dialog
      ref={dialog}
      className="dialog"
      aria-labelledby="delete-dashboard-title"
      onCancel={(event) => {
        event.preventDefault();
        if (!busy) close();
      }}
    >
      <h2 id="delete-dashboard-title">Delete dashboard?</h2>
      <p>
        <strong>{dashboard.name}</strong>
      </p>
      <p>
        Only this dashboard configuration will be removed. Your dataset and
        analytical artifacts remain available.
      </p>
      {error != null && <ErrorState error={error} />}
      <div className="dialog-actions">
        <button
          autoFocus
          className="button secondary"
          disabled={busy}
          onClick={close}
        >
          Keep dashboard
        </button>
        <button
          className="button danger"
          disabled={busy}
          onClick={() => void remove()}
        >
          {busy ? "Deleting…" : "Delete dashboard"}
        </button>
      </div>
    </dialog>
  );
}
export function DashboardList({ datasetId }: { datasetId: string }) {
  const { data, error, isLoading, mutate } = useDashboards(datasetId);
  const [pending, setPending] = useState<Dashboard | null>(null);
  const [message, setMessage] = useState("");
  const base = `/datasets/${datasetId}/dashboards`;
  return (
    <>
      <PageTitle
        eyebrow="YOUR ANALYTICAL WORKSPACE"
        title="Dashboards"
        description="Bring the charts that matter into one focused view."
        action={
          <Link className="button primary" href={`${base}/new`}>
            Create dashboard
          </Link>
        }
      />
      {message && (
        <p className="notice success" role="status">
          {message}
        </p>
      )}
      {isLoading ? (
        <Loading message="Loading dashboards…" />
      ) : error ? (
        <ErrorState error={error} retry={() => void mutate()} />
      ) : !data?.dashboards.length ? (
        <Empty title="No dashboards yet">
          Create a dashboard from your generated charts.
        </Empty>
      ) : (
        <div className="dashboard-list">
          {data.dashboards.map((item) => (
            <article key={item.dashboard_id} className="dashboard-list-item">
              <div>
                <Badge>{item.widgets?.length ?? 0} charts</Badge>
                <h2>
                  <Link href={`${base}/${item.dashboard_id}`}>{item.name}</Link>
                </h2>
                <p>{item.description || "No description"}</p>
                <p className="small muted">
                  Updated {date(item.updated_at)} · Version {item.version}
                </p>
              </div>
              <div className="dashboard-actions">
                <Link
                  className="button secondary"
                  href={`${base}/${item.dashboard_id}`}
                >
                  Open
                </Link>
                <Link
                  className="text-button"
                  href={`${base}/${item.dashboard_id}?edit=1`}
                >
                  Edit
                </Link>
                <button
                  className="text-button danger-text"
                  aria-label={`Delete ${item.name}`}
                  onClick={() => setPending(item)}
                >
                  Delete
                </button>
              </div>
            </article>
          ))}
        </div>
      )}
      {pending && (
        <DeleteDashboard
          dashboard={pending}
          close={() => setPending(null)}
          deleted={() => {
            setMessage(`${pending.name} was deleted.`);
            setPending(null);
            void mutate();
          }}
        />
      )}
    </>
  );
}
