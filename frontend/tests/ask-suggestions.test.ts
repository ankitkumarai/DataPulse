import { expect, it } from "vitest";
import { askSuggestions } from "@/lib/ask-suggestions";
import { profile } from "./fixtures";

it("generates questions from each dataset without customer-specific assumptions", () => {
  const questions = askSuggestions(profile);
  expect(questions.join(" ")).toContain("amount");
  expect(questions.join(" ")).toContain("region");
  expect(questions.join(" ")).not.toMatch(/customer_id|education|purchased/);
  const employee = {
    ...profile,
    columns: profile.columns.map((column) => ({
      ...column,
      column_name:
        column.column_name === "amount"
          ? "salary"
          : column.column_name === "region"
            ? "department"
            : column.column_name,
    })),
  };
  const next = askSuggestions(employee).join(" ");
  expect(next).toContain("average salary by department");
  expect(next).not.toMatch(/amount|region/);
});
it("does not suggest computations for empty or identifier columns", () => {
  const empty = {
    ...profile,
    columns: profile.columns.map((column) => ({
      ...column,
      is_all_null: true,
    })),
  };
  expect(askSuggestions(empty)).toEqual(askSuggestions());
});
