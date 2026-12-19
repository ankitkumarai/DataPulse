"use client";
import type { ReactNode } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  BarChart3,
  Plus,
  FileSpreadsheet,
  FileText,
  LayoutDashboard,
  MessageSquare,
  ScanSearch,
  ShieldCheck,
  SlidersHorizontal,
  Table2,
} from "lucide-react";
import { useResource } from "@/lib/data";
import { ErrorState, Loading } from "./ui";
import { datasetTabs } from "@/lib/routes";
import { Brand } from "./brand";
import { ReportExport } from "./report-export";
const sections = [...datasetTabs, "dashboards", "ask"] as const;
const sectionIcons = {
  overview: LayoutDashboard,
  profile: Table2,
  quality: ShieldCheck,
  cleaning: SlidersHorizontal,
  eda: ScanSearch,
  visualizations: BarChart3,
  report: FileText,
  dashboards: LayoutDashboard,
  ask: MessageSquare,
};
export function DatasetContext({
  id,
  children,
}: {
  id: string;
  children: ReactNode;
}) {
  const { data, error, isLoading, mutate } = useResource(id, "dataset");
  const pathname = usePathname();
  if (error)
    return (
      <>
        <Link href="/datasets" className="back-link">
          ← Back to datasets
        </Link>
        <ErrorState error={error} retry={() => void mutate()} />
      </>
    );
  if (isLoading || !data) return <Loading message="Opening dataset…" />;
  const base = `/datasets/${id}`;
  return (
    <div className="dataset-workspace">
      <aside className="dataset-sidebar" aria-label="Dataset sections">
        <div className="dataset-sidebar-brand">
          <Brand />
        </div>
        <nav aria-label="Dataset navigation" className="dataset-navigation">
          {sections.map((tab) => {
            const href = `${base}${tab === "overview" ? "" : `/${tab}`}`;
            const Icon = sectionIcons[tab];
            return (
              <Link
                key={tab}
                href={href}
                aria-current={
                  pathname === href ||
                  (tab === "dashboards" && pathname.startsWith(`${href}/`))
                    ? "page"
                    : undefined
                }
              >
                <Icon size={18} aria-hidden="true" />
                {tab === "ask"
                  ? "Ask DataForge-AI"
                  : tab === "eda"
                    ? "EDA"
                    : tab[0].toUpperCase() + tab.slice(1)}
              </Link>
            );
          })}
        </nav>
        <Link className="dataset-sidebar-upload" href="/#upload">
          <Plus size={16} aria-hidden="true" />
          Upload dataset
        </Link>
      </aside>
      <div className="dataset-content">
        <div className="dataset-heading">
          <div className="file-icon large">
            <FileSpreadsheet size={24} />
          </div>
          <div className="dataset-heading-copy">
            <h2>{data.original_filename}</h2>
            <p className="muted small">{data.dataset_id}</p>
          </div>
          {pathname === `${base}/report` && <ReportExport datasetId={id} />}
        </div>
        {children}
      </div>
    </div>
  );
}
