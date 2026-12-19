import type { InsightReport } from "@/types/api";
import { label } from "@/lib/format";
import { Badge, Empty, Evidence, Severity } from "./ui";
export function InsightsView({
  insights,
  chartIds = [],
}: {
  insights: InsightReport;
  chartIds?: string[];
}) {
  const charts = new Set(chartIds);
  return (
    <>
      <p className="section-intro">{insights.summary}</p>
      <p className="small muted">
        Evidence is computed by DataForge-AI. Explanations may use validated
        AI-assisted wording.
      </p>
      {insights.warnings.map((warning) => (
        <p className="notice" key={warning}>
          {label(warning)} · Deterministic explanations remain available.
        </p>
      ))}
      {insights.insights.length ? (
        <div className="insight-list">
          {insights.insights.map((insight, i) => (
            <article
              className={`insight insight-${insight.insight_type}`}
              key={insight.insight_id}
            >
              <div className="insight-number">
                {String(i + 1).padStart(2, "0")}
              </div>
              <div className="insight-body">
                <div className="meta-line">
                  <Badge>{label(insight.insight_type)}</Badge>
                  <Severity value={insight.severity} />
                  {insight.llm_generated && (
                    <Badge tone="accent">AI-assisted explanation</Badge>
                  )}
                </div>
                <h2>{insight.title}</h2>
                <p className="insight-summary">{insight.summary}</p>
                <p className="muted">{insight.detailed_explanation}</p>
                <div className="meta-line">
                  {insight.columns.map((column) => (
                    <code key={column}>{column}</code>
                  ))}
                </div>
                <p className="small muted">
                  Source: {insight.source} · Evidence strength:{" "}
                  {insight.evidence_strength}
                </p>
                <Evidence value={insight.evidence} />
                {insight.warnings.map((warning) => (
                  <p key={warning} className="small muted">
                    {warning}
                  </p>
                ))}
                {insight.visualization_ids
                  .filter((id) => charts.has(id))
                  .map((id) => (
                    <a key={id} className="chart-link" href={`#chart-${id}`}>
                      View associated {label(id.split(":")[0])} →
                    </a>
                  ))}
              </div>
            </article>
          ))}
        </div>
      ) : (
        <Empty title="No insights generated">
          The available evidence did not produce findings within the configured
          limits.
        </Empty>
      )}
      <Evidence
        title="Insight generation details"
        value={{
          generation_metadata: insights.generation_metadata,
          configuration: insights.configuration,
          omitted_insight_count: insights.omitted_insight_count,
          omitted_by_type: insights.omitted_by_type,
        }}
      />
    </>
  );
}
