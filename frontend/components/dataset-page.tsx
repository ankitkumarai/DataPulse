"use client";
import type { ReactNode } from "react";
import Link from "next/link";
import { ArrowRight, ChartNoAxesCombined, TableProperties } from "lucide-react";
import type { DatasetPreview, Report, ResourceMap } from "@/types/api";
import { useResource } from "@/lib/data";
import { bytes, label, number } from "@/lib/format";
import type { DatasetTab } from "@/lib/routes";
import {
  Empty,
  ErrorState,
  Loading,
  PageTitle,
  Section,
  Severity,
  Stat,
} from "./ui";
import { ProfileView } from "./profile-view";
import { QualityView } from "./quality-view";
import { CleaningView } from "./cleaning-view";
import { CleanedWorkflow } from "./cleaned-workflow";
import { EDAView } from "./eda-view";
import { ChartsView } from "./charts-view";
import { ReportView } from "./report-view";

function Resource<K extends keyof ResourceMap>({
  id,
  kind,
  children,
}: {
  id: string;
  kind: K;
  children: (data: ResourceMap[K]) => ReactNode;
}) {
  const { data, error, isLoading, mutate } = useResource(id, kind);
  if (error) return <ErrorState error={error} retry={() => void mutate()} />;
  if (isLoading || !data)
    return (
      <Loading
        message={`Preparing ${kind === "report" ? "your analytical report" : kind.replace("-", " ")}… Results are generated on request.`}
      />
    );
  return <>{children(data)}</>;
}

function PreviewCell({
  value,
}: {
  value: DatasetPreview["rows"][number][number];
}) {
  if (value === null)
    return <span className="preview-value-state">Missing</span>;
  if (value === "") return <span className="preview-value-state">Empty</span>;
  return <>{typeof value === "boolean" ? (value ? "True" : "False") : value}</>;
}

function SampleData({ preview }: { preview: DatasetPreview }) {
  const shown = preview.displayed_row_count;
  return (
    <Section
      title="Sample data"
      description={`The first ${shown} ${shown === 1 ? "row" : "rows"}, shown in the same column order as your dataset.`}
    >
      <div
        className="table-scroll sample-data-table"
        role="region"
        aria-label="Sample data preview"
        tabIndex={0}
      >
        <table>
          <caption className="sr-only">
            First {shown} of {preview.total_row_count} rows
          </caption>
          <thead>
            <tr>
              <th scope="col" className="sample-row-number">
                Row
              </th>
              {preview.columns.map((column) => (
                <th scope="col" key={column}>
                  {column}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {preview.rows.map((row, rowIndex) => (
              <tr key={rowIndex}>
                <th scope="row" className="sample-row-number numeric">
                  {rowIndex + 1}
                </th>
                {row.map((value, columnIndex) => (
                  <td
                    key={preview.columns[columnIndex]}
                    title={value === null ? undefined : String(value)}
                  >
                    <PreviewCell value={value} />
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="small muted sample-data-note">
        Showing {shown} of {number(preview.total_row_count)} rows. This is a
        read-only preview of your original data.
        {preview.truncated_cell_count > 0 &&
          ` ${number(preview.truncated_cell_count)} long ${preview.truncated_cell_count === 1 ? "value was" : "values were"} shortened for display.`}
      </p>
    </Section>
  );
}

function Overview({ report, id }: { report: Report; id: string }) {
  return (
    <>
      <div className="stats">
        <Stat label="Rows" value={number(report.dataset.row_count)} />
        <Stat label="Columns" value={number(report.dataset.column_count)} />
        <Stat label="Memory" value={bytes(report.dataset.memory_usage_bytes)} />
        <Stat
          label="Quality score"
          value={report.quality?.overall_score ?? "Not assessed"}
          detail={
            report.quality
              ? "Backend quality assessment"
              : "Quality unavailable"
          }
        />
      </div>
      <section className="overview-schema" aria-labelledby="schema-title">
        <p className="eyebrow">SCHEMA</p>
        <h2 id="schema-title">Columns</h2>
        <div className="overview-column-list">
          {report.schema_profile.columns.map((column) => (
            <div className="overview-column-chip" key={column.column_name}>
              <strong>{column.column_name}</strong>
              <span>{label(column.semantic_type)}</span>
            </div>
          ))}
        </div>
        {report.schema_profile.omitted_column_count > 0 && (
          <p className="small muted overview-schema-note">
            {number(report.schema_profile.omitted_column_count)} additional
            columns are available in the full profile.
          </p>
        )}
      </section>
      <Resource id={id} kind="preview">
        {(preview) => <SampleData preview={preview} />}
      </Resource>
      <div className="overview-summary">
        <div>
          <p className="eyebrow">THE BIG PICTURE</p>
          <h2>Your dataset at a glance.</h2>
          <p className="muted">{report.summary}</p>
          {report.quality && <Severity value={report.quality.overall_status} />}
        </div>
        <div className="overview-counts">
          <Stat
            label="Visualizations"
            value={
              report.visualizations?.generated_chart_count ?? "Unavailable"
            }
          />
          <Stat
            label="Grounded insights"
            value={report.insights?.generated_insight_count ?? "Unavailable"}
          />
        </div>
      </div>
      <Section
        title="Explore your analysis"
        description="Follow the evidence, from individual columns to the complete report."
      >
        <div className="explore-grid">
          {[
            {
              path: "profile",
              title: "Understand the structure",
              text: "Column types, missingness, and cardinality.",
              Icon: TableProperties,
            },
            {
              path: "visualizations",
              title: "See the relationships",
              text: "Generated charts with evidence and context.",
              Icon: ChartNoAxesCombined,
            },
          ].map(({ path, title, text, Icon }) => (
            <Link
              key={path}
              href={`/datasets/${id}/${path}`}
              className="explore-link"
            >
              <Icon size={23} strokeWidth={1.5} />
              <h3>{title}</h3>
              <p className="muted">{text}</p>
              <ArrowRight size={19} />
            </Link>
          ))}
        </div>
      </Section>
      <div className="notice">
        <div>
          <strong>Original data, preserved.</strong>
          <p>
            Cleaning recommendations remain proposals until you choose Clean
            Dataset. Cleaned downloads are stored separately from your original
            data.
          </p>
        </div>
      </div>
      <Link href={`/datasets/${id}/report`} className="button secondary">
        View complete analytical report <ArrowRight size={16} />
      </Link>
    </>
  );
}
export function DatasetPage({ id, tab }: { id: string; tab: DatasetTab }) {
  const titles: Record<DatasetTab, [string, string]> = {
    overview: ["Dataset overview", "A quick summary of your data."],
    profile: [
      "Dataset profile",
      "See each column, its type, and the values it contains.",
    ],
    quality: ["Data quality", "Find missing, duplicate, or unusual data."],
    cleaning: [
      "Cleaning recommendations",
      "Review suggested fixes and create a cleaned copy.",
    ],
    eda: [
      "Exploratory analysis",
      "Explore patterns, ranges, and relationships in your data.",
    ],
    visualizations: [
      "Visual explorations",
      "Understand your data through clear charts.",
    ],
    report: ["Analytical report", "View all results together in one place."],
  };
  const [title, description] = titles[tab];
  return (
    <>
      <PageTitle title={title} description={description} />
      {tab === "overview" ? (
        <Resource id={id} kind="report">
          {(report) => <Overview report={report} id={id} />}
        </Resource>
      ) : tab === "profile" ? (
        <Resource id={id} kind="profile">
          {(profile) => <ProfileView profile={profile} />}
        </Resource>
      ) : tab === "quality" ? (
        <Resource id={id} kind="quality">
          {(quality) => <QualityView quality={quality} />}
        </Resource>
      ) : tab === "cleaning" ? (
        <Resource id={id} kind="cleaning-plan">
          {(plan) => (
            <>
              <CleanedWorkflow key={id} id={id} />
              <CleaningView plan={plan} />
            </>
          )}
        </Resource>
      ) : tab === "eda" ? (
        <Resource id={id} kind="eda">
          {(eda) => <EDAView eda={eda} />}
        </Resource>
      ) : tab === "visualizations" ? (
        <Resource id={id} kind="visualizations">
          {(visualizations) => <ChartsView visualizations={visualizations} />}
        </Resource>
      ) : tab === "report" ? (
        <Resource id={id} kind="report">
          {(report) => <ReportView report={report} />}
        </Resource>
      ) : (
        <Empty title="Section unavailable" />
      )}
    </>
  );
}
