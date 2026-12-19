import type { EDAReport } from "@/types/api";
import { label, number } from "@/lib/format";
import { Badge, DataTable, Empty, Evidence, Section } from "./ui";
export function EDAView({ eda }: { eda: EDAReport }) {
  const metrics = [
    "count",
    "finite_count",
    "mean",
    "median",
    "std",
    "min",
    "max",
    "q1",
    "q3",
    "iqr",
    "skewness",
  ] as const;
  return (
    <>
      <p className="section-intro">{eda.summary}</p>
      <Section
        title="Numeric distributions"
        description="Descriptive statistics of existing numeric columns. No values are converted here."
      >
        {eda.numeric_analysis.length ? (
          <DataTable
            caption="Numeric descriptive statistics"
            headers={["Column", ...metrics.map(label), "Distribution"]}
          >
            {eda.numeric_analysis.map((column) => (
              <tr key={column.column_name}>
                <th scope="row">{column.column_name}</th>
                {metrics.map((metric) => (
                  <td
                    className="numeric"
                    key={metric}
                    title={String(column.statistics[metric] ?? "Not assessed")}
                  >
                    {number(column.statistics[metric])}
                  </td>
                ))}
                <td>
                  <Badge>{label(column.distribution_shape)}</Badge>
                  <Evidence
                    title="Distribution basis and quantiles"
                    value={{
                      basis: column.distribution_basis,
                      quantiles: column.quantiles,
                      statistics: column.statistics,
                      unavailable_reason: column.unavailable_reason,
                    }}
                  />
                </td>
              </tr>
            ))}
          </DataTable>
        ) : (
          <Empty title="No analytical numeric columns">
            Numeric-looking strings and protected identifiers do not receive
            numeric analysis.
          </Empty>
        )}
      </Section>
      <Section title="Categorical composition">
        {eda.categorical_analysis.length ? (
          <div className="two-column">
            {eda.categorical_analysis.map((column) => (
              <article className="analysis-block" key={column.column_name}>
                <h3>{column.column_name}</h3>
                <p className="muted small">
                  {column.unique_count} unique values · Largest category:{" "}
                  {column.top_category_percentage}% · {column.missing_count}{" "}
                  missing
                </p>
                <DataTable
                  caption={`Top categories for ${column.column_name}`}
                  headers={["Category", "Count", "Share"]}
                >
                  {column.top_values.map((value, i) => (
                    <tr key={i}>
                      <td>
                        {value.value}
                        {value.value_truncated && (
                          <span className="muted"> (truncated)</span>
                        )}
                      </td>
                      <td>{number(value.count)}</td>
                      <td>{number(value.percentage)}%</td>
                    </tr>
                  ))}
                </DataTable>
                <p className="muted small">
                  {column.omitted_category_count} additional categories omitted.
                </p>
              </article>
            ))}
          </div>
        ) : (
          <Empty title="No categorical analysis">
            No eligible categorical columns were identified.
          </Empty>
        )}
      </Section>
      <Section title="Temporal coverage">
        {eda.datetime_analysis.length ? (
          <DataTable
            caption="Datetime coverage"
            headers={[
              "Column",
              "Observed",
              "Earliest",
              "Latest",
              "Range (seconds)",
              "Missing",
            ]}
          >
            {eda.datetime_analysis.map((column) => (
              <tr key={column.column_name}>
                <th scope="row">{column.column_name}</th>
                <td>{column.statistics.count}</td>
                <td>{column.statistics.minimum_datetime ?? "Unavailable"}</td>
                <td>{column.statistics.maximum_datetime ?? "Unavailable"}</td>
                <td>{number(column.statistics.date_range_seconds)}</td>
                <td>
                  {column.missing_count}
                  {column.statistics.warning && (
                    <p>{column.statistics.warning}</p>
                  )}
                </td>
              </tr>
            ))}
          </DataTable>
        ) : (
          <Empty title="No native datetime coverage">
            Date-like strings are not automatically converted into dates.
          </Empty>
        )}
      </Section>
      <Section
        title="Text structure"
        description="Length statistics only. Raw text and semantic interpretation are not included."
      >
        {eda.text_analysis.length ? (
          <DataTable
            caption="Text length statistics"
            headers={[
              "Column",
              "Observed",
              "Missing",
              "Minimum length",
              "Maximum length",
              "Mean length",
              "Median length",
              "Empty",
              "Whitespace only",
            ]}
          >
            {eda.text_analysis.map((column) => (
              <tr key={column.column_name}>
                <th scope="row">{column.column_name}</th>
                {[
                  column.non_null_count,
                  column.missing_count,
                  column.min_length,
                  column.max_length,
                  column.mean_length,
                  column.median_length,
                  column.empty_string_count,
                  column.whitespace_only_count,
                ].map((value, i) => (
                  <td key={i}>{number(value)}</td>
                ))}
              </tr>
            ))}
          </DataTable>
        ) : (
          <Empty title="No text summaries">
            No eligible text columns were identified.
          </Empty>
        )}
      </Section>
      <Section
        title="Numeric associations"
        description={`Pearson correlations · strong association threshold ${eda.options.strong_correlation_threshold}. Association does not establish causation.`}
      >
        {eda.correlations.strong_pairs.length ? (
          <DataTable
            caption="Strong correlations"
            headers={[
              "Column",
              "Related column",
              "Correlation",
              "Paired observations",
              "Method",
            ]}
          >
            {eda.correlations.strong_pairs.map((pair) => (
              <tr key={`${pair.column_a}:${pair.column_b}`}>
                <th scope="row">{pair.column_a}</th>
                <td>{pair.column_b}</td>
                <td>{pair.correlation}</td>
                <td>{pair.pair_count}</td>
                <td>{pair.method}</td>
              </tr>
            ))}
          </DataTable>
        ) : (
          <Empty title="No strong correlations">
            No strong correlations were detected using the configured threshold
            and eligible observations.
          </Empty>
        )}
        {eda.correlations.columns.length > 0 && (
          <details className="matrix">
            <summary>
              View correlation matrix ({eda.correlations.columns.length}{" "}
              columns)
            </summary>
            <DataTable
              caption="Pearson correlation matrix"
              headers={["Column", ...eda.correlations.columns]}
            >
              {eda.correlations.matrix.map((row, i) => (
                <tr key={eda.correlations.columns[i]}>
                  <th scope="row">{eda.correlations.columns[i]}</th>
                  {row.map((value, j) => (
                    <td
                      key={j}
                      title={`Paired observations: ${eda.correlations.pair_counts[i]?.[j]}`}
                    >
                      {value == null ? "Unavailable" : number(value)}
                    </td>
                  ))}
                </tr>
              ))}
            </DataTable>
            <p className="muted small">{eda.correlations.unavailable_policy}</p>
          </details>
        )}
        <Evidence
          title="Correlation exclusions"
          value={eda.correlations.excluded_columns}
        />
      </Section>
      <Evidence
        title="Analytical limitations and configuration"
        value={{
          limitations: eda.limitations,
          options: eda.options,
          grouped_relationships_status: eda.grouped_relationships_status,
        }}
      />
    </>
  );
}
