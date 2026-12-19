import type { Profile } from "@/types/api";

export function askSuggestions(profile?: Profile): string[] {
  if (!profile)
    return ["How many rows are in the dataset?", "Summarize the dataset."];
  const columns = profile.columns.filter(
    (column) =>
      !column.is_all_null &&
      !column.is_potential_identifier &&
      column.semantic_type !== "identifier",
  );
  const numeric = columns.find(
    (column) =>
      column.semantic_type === "numeric" &&
      (column.numeric_statistics?.finite_count ?? 0) > 0,
  );
  const category = columns.find(
    (column) =>
      column.semantic_type === "categorical" &&
      !column.is_high_cardinality &&
      !column.is_constant,
  );
  const questions: string[] = [];
  if (category)
    questions.push(`What are the different ${category.column_name} values?`);
  if (numeric) questions.push(`What is the average ${numeric.column_name}?`);
  if (category && numeric) {
    questions.push(
      `What is the average ${numeric.column_name} by ${category.column_name}?`,
    );
    questions.push(
      `Create a bar chart of average ${numeric.column_name} by ${category.column_name}.`,
    );
  } else if (category) {
    questions.push(`How many rows are there for each ${category.column_name}?`);
  } else if (numeric) {
    questions.push(`What is the highest ${numeric.column_name}?`);
  }
  return [
    ...questions,
    "How many rows are in the dataset?",
    "Summarize the dataset.",
  ].slice(0, 4);
}
