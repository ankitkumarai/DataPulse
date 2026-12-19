import {
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { ProfileView } from "@/components/profile-view";
import { QualityView } from "@/components/quality-view";
import { CleaningView } from "@/components/cleaning-view";
import { EDAView } from "@/components/eda-view";
import { ChartsView } from "@/components/charts-view";
import { InsightsView } from "@/components/insights-view";
import { ReportView } from "@/components/report-view";
import { downloadPdf, exportVisualizationsPdf } from "@/lib/export-api";
import { profile, report } from "./fixtures";
import executionExample from "../../docs/cleaning-example.json";
import type { CleaningSection } from "@/types/api";
vi.mock("next/dynamic", () => ({
  default: () =>
    function MockPlot() {
      return <div role="img" aria-label="Backend chart specification" />;
    },
}));
vi.mock("@/lib/export-api", () => ({
  downloadPdf: vi.fn(),
  exportVisualizationsPdf: vi.fn(),
}));
const quality = report.quality!;
const eda = report.eda!;
const visualizations = report.visualizations!;
const insights = report.insights!;
describe("analytical views", () => {
  it("renders schema, inferred types and missingness", () => {
    render(<ProfileView profile={profile} />);
    expect(
      screen.getByRole("region", { name: "Column schema and missingness" }),
    ).toHaveTextContent("customer_id");
    expect(screen.getAllByText("identifier").length).toBeGreaterThan(0);
    expect(screen.getByText("Missing %")).toBeVisible();
  });
  it("preserves nullable quality scores", () => {
    render(
      <QualityView
        quality={{
          ...quality,
          overall_score: null,
          overall_status: "not_assessed",
        }}
      />,
    );
    expect(screen.getAllByText("not assessed").length).toBeGreaterThan(0);
    expect(screen.getByText("—")).toBeVisible();
  });
  it("renders all quality dimensions, issues and recommendations", () => {
    render(<QualityView quality={quality} />);
    for (const dimension of quality.dimensions)
      expect(
        screen.getByRole("heading", {
          name: dimension.dimension.replaceAll("_", " "),
        }),
      ).toBeVisible();
    expect(
      screen.getByRole("heading", { name: "Recommendations" }),
    ).toBeVisible();
    expect(
      screen.getByRole("heading", { name: "Issues to understand" }),
    ).toBeVisible();
  });
  it("distinguishes cleaning decisions from unavailable execution", () => {
    render(
      <CleaningView
        plan={report.cleaning.proposed_plan}
        cleaning={report.cleaning}
      />,
    );
    expect(
      screen.getByText("Recommendations are not executions"),
    ).toBeVisible();
    for (const heading of ["Recommended actions", "Needs review", "Abstained"])
      expect(screen.getByRole("heading", { name: heading })).toBeVisible();
    expect(screen.queryByText("Data cleaned")).toBeNull();
  });
  it("renders an unavailable cleaning plan", () => {
    render(<CleaningView plan={null} />);
    expect(screen.getByText("Cleaning plan unavailable")).toBeVisible();
  });
  it("shows supplied execution audits separately from proposed decisions", () => {
    const execution = executionExample as NonNullable<
      CleaningSection["execution_result"]
    >;
    render(
      <CleaningView
        plan={report.cleaning.proposed_plan}
        cleaning={{
          ...report.cleaning,
          execution_status: "executed",
          executed_action_count: execution.operations_applied,
          execution_result: execution,
          cleaning_summary: "A separate execution audit was supplied.",
        }}
      />,
    );
    expect(screen.getByText("Execution audit available")).toBeVisible();
    const audit = screen.getByRole("region", {
      name: "Cleaning execution audit",
    });
    expect(within(audit).getAllByText("Validation passed")).toHaveLength(
      execution.audit_log.length,
    );
    expect(
      screen.getByRole("heading", { name: "Recommended actions" }),
    ).toBeVisible();
    expect(screen.getByText(/Executed · 5 operations/)).toBeVisible();
  });
  it("renders numeric, category, datetime, text and correlations", () => {
    render(<EDAView eda={eda} />);
    for (const caption of [
      "Numeric descriptive statistics",
      "Datetime coverage",
      "Text length statistics",
      "Strong correlations",
      "Pearson correlation matrix",
    ])
      expect(
        screen.getByRole("region", { name: caption, hidden: true }),
      ).toBeInTheDocument();
    expect(screen.getByText("Categorical composition")).toBeVisible();
  });
  it("handles no strong relationships", () => {
    render(
      <EDAView
        eda={{
          ...eda,
          correlations: { ...eda.correlations, strong_pairs: [] },
        }}
      />,
    );
    expect(screen.getByText("No strong correlations")).toBeVisible();
    expect(
      screen.getByText(/configured threshold and eligible observations/),
    ).toBeVisible();
  });
  it("handles all empty EDA sections", () => {
    render(
      <EDAView
        eda={{
          ...eda,
          numeric_analysis: [],
          categorical_analysis: [],
          datetime_analysis: [],
          text_analysis: [],
        }}
      />,
    );
    expect(screen.getByText("No analytical numeric columns")).toBeVisible();
    expect(screen.getByText("No categorical analysis")).toBeVisible();
    expect(screen.getByText("No native datetime coverage")).toBeVisible();
    expect(screen.getByText("No text summaries")).toBeVisible();
  });
  it("renders chart metadata and lazy viewer", async () => {
    render(
      <ChartsView
        visualizations={{
          ...visualizations,
          charts: [visualizations.charts[0]],
        }}
      />,
    );
    expect(screen.getByText(visualizations.charts[0].title)).toBeVisible();
    expect(
      await screen.findByRole("img", { name: "Backend chart specification" }),
    ).toBeVisible();
    expect(screen.getByRole("button", { name: "Expand chart" })).toBeVisible();
  });
  it("downloads every generated visualization as one PDF", async () => {
    const file = {
      blob: new Blob(["%PDF-visuals"], { type: "application/pdf" }),
      filename: "dataforge-ai-analysis-visualizations.pdf",
    };
    vi.mocked(exportVisualizationsPdf).mockResolvedValue(file);
    render(<ChartsView visualizations={visualizations} />);
    fireEvent.click(screen.getByRole("button", { name: "Download Visuals" }));
    await waitFor(() =>
      expect(exportVisualizationsPdf).toHaveBeenCalledWith(
        visualizations.dataset_id,
        expect.any(AbortSignal),
      ),
    );
    expect(downloadPdf).toHaveBeenCalledWith(file);
    expect(screen.getByRole("status")).toHaveTextContent(
      "Visuals PDF downloaded",
    );
  });
  it("handles no charts", () => {
    render(
      <ChartsView
        visualizations={{
          ...visualizations,
          charts: [],
          generated_chart_count: 0,
        }}
      />,
    );
    expect(screen.getByText("No charts generated")).toBeVisible();
    expect(
      screen.queryByRole("button", { name: "Download Visuals" }),
    ).not.toBeInTheDocument();
  });
  it("renders insight evidence, severity and AI wording provenance", () => {
    const insight = { ...insights.insights[0], llm_generated: true };
    render(<InsightsView insights={{ ...insights, insights: [insight] }} />);
    expect(screen.getByText("AI-assisted explanation")).toBeVisible();
    expect(screen.getByText(insight.severity)).toBeVisible();
    expect(screen.getByText("Evidence")).toBeVisible();
    expect(
      screen.getByText(/Evidence is computed by DataForge-AI/),
    ).toBeVisible();
  });
  it("links only actual chart IDs", () => {
    const item = {
      ...insights.insights[0],
      visualization_ids: ["real", "invented"],
    };
    render(
      <InsightsView
        insights={{ ...insights, insights: [item] }}
        chartIds={["real"]}
      />,
    );
    expect(screen.getAllByRole("link")).toHaveLength(1);
    expect(screen.getByRole("link")).toHaveAttribute("href", "#chart-real");
  });
  it("handles no insights", () => {
    render(<InsightsView insights={{ ...insights, insights: [] }} />);
    expect(screen.getByText("No insights generated")).toBeVisible();
  });
  it("renders all report sections, warnings and limitations", () => {
    render(<ReportView report={report} />);
    const toc = screen.getByRole("navigation", { name: "Report contents" });
    expect(within(toc).getAllByRole("link")).toHaveLength(10);
    expect(screen.getByRole("heading", { name: "Warnings" })).toBeVisible();
    expect(screen.getByRole("heading", { name: "Limitations" })).toBeVisible();
    expect(screen.getByText(report.limitations[0].description)).toBeVisible();
  });
  it("explains unavailable report sections", () => {
    render(
      <ReportView
        report={{
          ...report,
          quality: null,
          eda: null,
          insights: null,
          visualizations: null,
          warnings: [],
        }}
      />,
    );
    expect(screen.getByText("Quality report unavailable")).toBeVisible();
    expect(screen.getByText("EDA unavailable")).toBeVisible();
    expect(screen.getByText("No warnings listed")).toBeVisible();
  });
});
