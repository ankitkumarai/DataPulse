import type { QualityReport } from "@/types/api";
import { label } from "@/lib/format";
import { Empty, Evidence, Section, Severity } from "./ui";
export function QualityView({ quality }: { quality: QualityReport }) {
  return (
    <>
      <div className="quality-overview">
        <div>
          <p className="eyebrow">OVERALL QUALITY</p>
          <div className="quality-score">
            {quality.overall_score ?? "—"}
            <span>/ 100</span>
          </div>
          <Severity value={quality.overall_status} />
        </div>
        <div>
          <h2>A measured view of data quality</h2>
          <p className="muted">{quality.summary}</p>
          <p className="small muted">
            Scores are backend screening heuristics. A high score does not
            establish properties that were not assessed.
          </p>
        </div>
      </div>
      <div className="dimension-grid">
        {quality.dimensions.map((dimension) => (
          <article key={dimension.dimension} className="dimension">
            <h3>{label(dimension.dimension)}</h3>
            <strong>
              {dimension.score ?? "Not assessed"}
              {dimension.score != null && <small> / 100</small>}
            </strong>
            <Severity value={dimension.status} />
            <p className="muted small">{dimension.explanation}</p>
            <Evidence
              title="Score calculation"
              value={{
                formula: dimension.formula,
                weight: dimension.weight,
                effective_weight: dimension.effective_weight,
                indicators: dimension.indicators,
                issue_count: dimension.issue_count,
              }}
            />
          </article>
        ))}
      </div>
      <Section
        title="Issues to understand"
        description="Severity and thresholds come directly from the quality engine."
      >
        {quality.issues.length ? (
          <div className="issue-list">
            {quality.issues.map((issue) => (
              <article className="issue" key={issue.id}>
                <div className="item-heading">
                  <h3>{issue.title}</h3>
                  <Severity value={issue.severity} />
                </div>
                <p>{issue.message}</p>
                <p className="muted small">
                  {issue.column_name ?? "Dataset-wide"} ·{" "}
                  {label(issue.dimension)} ·{" "}
                  {issue.affects_score ? "Affects score" : "Context only"}
                </p>
                <Evidence
                  value={{
                    metric: issue.metric,
                    value: issue.value,
                    threshold: issue.threshold,
                    affected_rows: issue.affected_rows,
                    affected_percentage: issue.affected_percentage,
                  }}
                />
              </article>
            ))}
          </div>
        ) : (
          <Empty title="No quality issues reported">
            The available checks did not identify quality issues.
          </Empty>
        )}
      </Section>
      <Section title="Recommendations">
        {quality.recommendations.length ? (
          <ul className="recommendations">
            {quality.recommendations.map((item) => (
              <li key={item.issue_id}>
                <Severity value={item.severity} />
                <p>{item.message}</p>
              </li>
            ))}
          </ul>
        ) : (
          <Empty title="No recommendations">
            There are no quality recommendations for this snapshot.
          </Empty>
        )}
      </Section>
      <Evidence title="Overall score formula" value={quality.overall_formula} />
    </>
  );
}
