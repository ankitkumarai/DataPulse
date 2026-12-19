"use client";
import { useMemo, useState } from "react";
import type { Profile, SchemaColumn } from "@/types/api";
import { bytes, label, number } from "@/lib/format";
import {
  Badge,
  DataTable,
  Empty,
  Evidence,
  Percent,
  Section,
  Stat,
} from "./ui";

export function SchemaTable({
  columns,
  omitted = 0,
}: {
  columns: SchemaColumn[];
  omitted?: number;
}) {
  const [sort, setSort] = useState<"name" | "missing" | "unique">("name");
  const sorted = useMemo(
    () =>
      [...columns].sort((a, b) =>
        sort === "name"
          ? a.column_name.localeCompare(b.column_name)
          : sort === "missing"
            ? b.missing_percentage - a.missing_percentage
            : b.unique_percentage - a.unique_percentage,
      ),
    [columns, sort],
  );
  if (!columns.length)
    return (
      <Empty title="No schema columns to display">
        The schema is empty or its display limit is zero.
      </Empty>
    );
  return (
    <>
      <div className="table-tools">
        <label>
          Sort columns{" "}
          <select
            value={sort}
            onChange={(event) => setSort(event.target.value as typeof sort)}
          >
            <option value="name">Column name</option>
            <option value="missing">Missingness, high to low</option>
            <option value="unique">Uniqueness, high to low</option>
          </select>
        </label>
        <span
          className="muted small"
          title="Semantic types are inferred by the backend profiler, not the browser."
        >
          Types are profiler classifications
        </span>
      </div>
      <DataTable
        caption="Column schema and missingness"
        headers={[
          "Column",
          "Data type",
          "Semantic type",
          "Missing count",
          "Missing %",
          "Unique",
          "Unique %",
          "Constant",
          "Potential identifier",
          "High cardinality",
        ]}
      >
        {sorted.map((column) => (
          <tr key={column.column_name}>
            <th scope="row">{column.column_name}</th>
            <td>
              <code>{column.pandas_dtype}</code>
            </td>
            <td>
              <Badge>{label(column.semantic_type)}</Badge>
            </td>
            <td>{number(column.missing_count)}</td>
            <td>
              <Percent value={column.missing_percentage} />
            </td>
            <td>{number(column.unique_count)}</td>
            <td>{number(column.unique_percentage)}%</td>
            <td>{column.is_constant ? "Yes" : "No"}</td>
            <td>{column.is_potential_identifier ? "Yes" : "No"}</td>
            <td>{column.is_high_cardinality ? "Yes" : "No"}</td>
          </tr>
        ))}
      </DataTable>
      {omitted > 0 && (
        <p className="notice">
          {omitted} additional schema columns omitted by the backend display
          limit.
        </p>
      )}
    </>
  );
}
export function ProfileView({ profile }: { profile: Profile }) {
  return (
    <>
      <div className="stats">
        <Stat label="Rows" value={number(profile.row_count)} />
        <Stat label="Columns" value={number(profile.column_count)} />
        <Stat
          label="Duplicate rows"
          value={number(profile.duplicate_row_count)}
          detail={`${profile.duplicate_row_percentage}% of rows`}
        />
        <Stat label="Memory" value={bytes(profile.memory_usage_bytes)} />
      </div>
      <Section
        title="Know every column"
        description="Structure, completeness, and cardinality — as measured by the dataset profiler."
      >
        <SchemaTable columns={profile.columns} />
      </Section>
      {profile.missing_cell_count === 0 && (
        <p className="notice success">
          No missing cells were identified by the profiler.
        </p>
      )}
      <Evidence
        value={{
          rule_version: profile.rule_version,
          options: profile.options,
          semantic_type_counts: profile.semantic_type_counts,
          positive_infinity_count: profile.positive_infinity_count,
          negative_infinity_count: profile.negative_infinity_count,
        }}
        title="Profile configuration and metadata"
      />
    </>
  );
}
