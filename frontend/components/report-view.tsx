import type { Report } from "@/types/api";
import { bytes, label, number } from "@/lib/format";
import { Badge, Empty, Evidence, Section, Stat } from "./ui";
import { SchemaTable } from "./profile-view";
import { QualityView } from "./quality-view";
import { CleaningView } from "./cleaning-view";
import { EDAView } from "./eda-view";
import { ChartsView } from "./charts-view";
import { InsightsView } from "./insights-view";
const sections = [
  ["dataset", "Dataset overview"],
  ["schema", "Schema / Profile"],
  ["quality", "Data quality"],
  ["cleaning", "Cleaning"],
  ["eda", "Exploratory analysis"],
  ["visualizations", "Visualizations"],
  ["insights", "Insights"],
  ["summary", "Summary"],
  ["warnings", "Warnings"],
  ["limitations", "Limitations"],
];
function Unavailable({ name }: { name: string }) {
  return (
    <Empty title={`${name} unavailable`}>
      This artifact was not supplied with the report. No results have been
      inferred.
    </Empty>
  );
}
export function ReportView({ report }: { report: Report }) {
  return (
    <>
      <div className="report-meta">
        <Badge>Report v{report.report_version}</Badge>
        <Badge>{report.dataset.source} snapshot</Badge>
        <span className="small muted">Generated {report.generated_at}</span>
      </div>
      <nav aria-label="Report contents" className="report-toc">
        {sections.map(([id, name], i) => (
          <a key={id} href={`#report-${id}`}>
            <span>{String(i + 1).padStart(2, "0")}</span>
            {name}
          </a>
        ))}
      </nav>
      <Section id="report-dataset" title="Dataset overview">
        <div className="stats">
          <Stat label="Rows" value={number(report.dataset.row_count)} />
          <Stat label="Columns" value={number(report.dataset.column_count)} />
          <Stat
            label="Memory"
            value={bytes(report.dataset.memory_usage_bytes)}
          />
          <Stat
            label="Duplicate rows"
            value={number(report.dataset.duplicate_row_count)}
            detail={`${report.dataset.duplicate_row_percentage}% of rows`}
          />
        </div>
        <p className="muted small">
          Dataset {report.dataset_id} ·{" "}
          {report.dataset.columns_with_missingness} columns with missingness ·{" "}
          {report.dataset.missing_cell_count} missing cells
        </p>
      </Section>
      <Section id="report-schema" title="Schema / Profile">
        <SchemaTable
          columns={report.schema_profile.columns}
          omitted={report.schema_profile.omitted_column_count}
        />
      </Section>
      <Section id="report-quality" title="Data quality">
        {report.quality ? (
          <QualityView quality={report.quality} />
        ) : (
          <Unavailable name="Quality report" />
        )}
      </Section>
      <Section id="report-cleaning" title="Cleaning">
        <CleaningView
          plan={report.cleaning.proposed_plan}
          cleaning={report.cleaning}
        />
      </Section>
      <Section id="report-eda" title="Exploratory analysis">
        {report.eda ? <EDAView eda={report.eda} /> : <Unavailable name="EDA" />}
      </Section>
      <Section id="report-visualizations" title="Visualizations">
        {report.visualizations ? (
          <ChartsView visualizations={report.visualizations} />
        ) : (
          <Unavailable name="Visualizations" />
        )}
      </Section>
      <Section id="report-insights" title="Insights">
        {report.insights ? (
          <InsightsView
            insights={report.insights}
            chartIds={report.visualizations?.charts.map(
              (chart) => chart.chart_id,
            )}
          />
        ) : (
          <Unavailable name="Insights" />
        )}
      </Section>
      <Section id="report-summary" title="Summary">
        <p className="report-summary">{report.summary}</p>
      </Section>
      <Section id="report-warnings" title="Warnings">
        {report.warnings.length ? (
          <ul className="warning-list">
            {report.warnings.map((warning, i) => (
              <li key={i}>
                <Badge tone="warning">{label(warning.category)}</Badge>
                <p>{warning.message}</p>
                <span className="small muted">
                  {warning.source} · {warning.code}
                </span>
              </li>
            ))}
          </ul>
        ) : (
          <Empty title="No warnings listed">
            There are no displayed warnings in this report.
          </Empty>
        )}
        {report.metadata.omitted_warning_count > 0 && (
          <p className="notice">
            {report.metadata.omitted_warning_count} additional warnings omitted
            by the report limit.
          </p>
        )}
      </Section>
      <Section id="report-limitations" title="Limitations">
        <ul className="limitations">
          {report.limitations.map((limitation) => (
            <li key={limitation.code}>
              <strong>{label(limitation.code)}</strong>
              <p className="muted">{limitation.description}</p>
            </li>
          ))}
        </ul>
      </Section>
      <Evidence
        title="Reproducibility, availability and configuration"
        value={{
          report_id: report.report_id,
          report_version: report.report_version,
          metadata: report.metadata,
        }}
      />
    </>
  );
}
