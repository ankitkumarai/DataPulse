import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { AskAnswer, AskWorkspace } from "@/components/ask-workspace";
import { askDataset, type AskResult } from "@/lib/ask-api";
import { answer } from "./ask-fixtures";
import { report } from "./fixtures";
vi.mock("@/lib/data", () => ({ useResource: () => ({ data: undefined }) }));
vi.mock("@/lib/ask-api", () => ({ askDataset: vi.fn() }));
vi.mock("@/components/charts-view", () => ({
  ChartCard: ({ chart }: { chart: { title: string } }) => (
    <div>Existing chart: {chart.title}</div>
  ),
}));
beforeEach(() => vi.clearAllMocks());
it("sends with Enter and keeps Shift+Enter for a new line", async () => {
  vi.mocked(askDataset).mockResolvedValue(answer);
  render(<AskWorkspace datasetId={answer.dataset_id} />);
  const input = screen.getByLabelText("Your question");
  fireEvent.change(input, { target: { value: "Average revenue" } });
  fireEvent.keyDown(input, { key: "Enter", shiftKey: true });
  expect(askDataset).not.toHaveBeenCalled();
  fireEvent.keyDown(input, { key: "Enter" });
  await screen.findByText("58.55");
  expect(askDataset).toHaveBeenCalledOnce();
});
it("has an accessible question form and supported example prompts", () => {
  render(<AskWorkspace datasetId={answer.dataset_id} />);
  expect(screen.getByRole("button", { name: "Ask question" })).toBeDisabled();
  fireEvent.click(
    screen.getByRole("button", {
      name: "How many rows are in the dataset?",
    }),
  );
  expect(screen.getByLabelText("Your question")).toHaveValue(
    "How many rows are in the dataset?",
  );
  expect(screen.getByLabelText("Your question")).toHaveFocus();
  expect(screen.getByRole("button", { name: "Ask question" })).toBeEnabled();
});
it("disables duplicate submissions and renders the scalar answer and evidence", async () => {
  let complete!: (value: AskResult) => void;
  vi.mocked(askDataset).mockReturnValue(
    new Promise((resolve) => {
      complete = resolve;
    }),
  );
  render(<AskWorkspace datasetId={answer.dataset_id} />);
  fireEvent.change(screen.getByLabelText("Your question"), {
    target: { value: "Average revenue" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Ask question" }));
  expect(screen.getByRole("button", { name: "Analyzing…" })).toBeDisabled();
  expect(screen.getByRole("status")).toHaveTextContent("Preparing your answer");
  await act(async () => complete(answer));
  expect(screen.getByText("58.55")).toBeVisible();
  fireEvent.click(screen.getByText("View evidence"));
  expect(screen.getByRole("heading", { name: "Evidence" })).toBeVisible();
  expect(screen.getByText("Valid observations: 20")).toBeVisible();
  expect(askDataset).toHaveBeenCalledOnce();
});
it("renders tables, null values and warnings", () => {
  render(
    <AskAnswer
      answer={{
        ...answer,
        answer_type: "table",
        table: {
          columns: ["group", "value"],
          rows: [
            ["West", 8.5],
            ["East", null],
          ],
        },
        warnings: ["Output truncated"],
      }}
      choose={vi.fn()}
    />,
  );
  expect(screen.getByRole("table")).toHaveTextContent("West");
  expect(screen.getByText("Not available")).toBeVisible();
  expect(screen.getByText("Output truncated")).toBeVisible();
});
it("uses the existing chart renderer", () => {
  const chart = report.visualizations!.charts[0];
  render(
    <AskAnswer
      answer={{ ...answer, answer_type: "chart", chart }}
      choose={vi.fn()}
    />,
  );
  expect(screen.getByText(`Existing chart: ${chart.title}`)).toBeVisible();
});
it("offers clarification choices without silently submitting", () => {
  const choose = vi.fn();
  render(
    <AskAnswer
      answer={{
        ...answer,
        status: "clarification",
        answer_type: "clarification",
        values: {},
        evidence: [],
        clarification_options: ["Average revenue"],
      }}
      choose={choose}
    />,
  );
  fireEvent.click(screen.getByRole("button", { name: "Average revenue" }));
  expect(choose).toHaveBeenCalledWith("Average revenue");
  expect(askDataset).not.toHaveBeenCalled();
});
it("shows unsupported questions and provider unavailability without invented results", () => {
  render(
    <AskAnswer
      answer={{
        ...answer,
        status: "unsupported",
        answer_type: "unsupported",
        values: {},
        evidence: [],
        summary: "Predictions are not supported.",
        execution_metadata: {
          ...answer.execution_metadata,
          provider_status: "timeout",
        },
      }}
      choose={vi.fn()}
    />,
  );
  expect(screen.getByRole("heading", { name: "Not supported" })).toBeVisible();
  expect(
    screen.getByText(/optional language provider was unavailable/),
  ).toBeVisible();
  expect(
    screen.queryByRole("heading", { name: "Evidence" }),
  ).not.toBeInTheDocument();
});
it.each(["api", "computation"])(
  "shows %s failure with retry and preserves the question",
  async (kind) => {
    if (kind === "api")
      vi.mocked(askDataset).mockRejectedValueOnce(new Error("private"));
    else
      vi.mocked(askDataset).mockResolvedValueOnce({
        ...answer,
        status: "error",
        answer_type: "error",
        summary: "Please retry.",
      });
    render(<AskWorkspace datasetId={answer.dataset_id} />);
    fireEvent.change(screen.getByLabelText("Your question"), {
      target: { value: "Average revenue" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Ask question" }));
    await waitFor(() => expect(screen.getByRole("alert")).toBeVisible());
    expect(screen.getByLabelText("Your question")).toHaveValue(
      "Average revenue",
    );
    vi.mocked(askDataset).mockResolvedValueOnce(answer);
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    await waitFor(() => expect(screen.getByText("58.55")).toBeVisible());
  },
);
it("cancels an in-flight question on navigation", () => {
  vi.mocked(askDataset).mockReturnValue(new Promise(() => {}));
  const view = render(<AskWorkspace datasetId={answer.dataset_id} />);
  fireEvent.change(screen.getByLabelText("Your question"), {
    target: { value: "Average revenue" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Ask question" }));
  const signal = vi.mocked(askDataset).mock.calls[0][2];
  view.unmount();
  expect(signal?.aborted).toBe(true);
});
it("keeps successive questions and answers in separate chat messages", async () => {
  vi.mocked(askDataset).mockResolvedValue(answer);
  render(<AskWorkspace datasetId={answer.dataset_id} />);
  for (const question of ["Average revenue", "Average amount"]) {
    fireEvent.change(screen.getByLabelText("Your question"), {
      target: { value: question },
    });
    fireEvent.click(screen.getByRole("button", { name: "Ask question" }));
    await waitFor(() =>
      expect(screen.getByLabelText("Your question")).toHaveValue(""),
    );
  }
  const questions = screen.getAllByRole("article", { name: "Your message" });
  expect(questions).toHaveLength(2);
  expect(questions[0]).toHaveTextContent("Average revenue");
  expect(questions[1]).toHaveTextContent("Average amount");
  expect(questions[0]).toHaveClass("ask-message-user");
  const responses = screen.getAllByRole("article", {
    name: "DataForge-AI response",
  });
  expect(responses).toHaveLength(2);
  expect(responses[0]).toHaveClass("ask-message-assistant");
  expect(responses[0]).toHaveTextContent("58.55");
});
it("clears conversation when switching datasets", async () => {
  vi.mocked(askDataset).mockResolvedValue(answer);
  const view = render(<AskWorkspace datasetId={answer.dataset_id} />);
  fireEvent.change(screen.getByLabelText("Your question"), {
    target: { value: "Average revenue" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Ask question" }));
  await screen.findByText("58.55");
  view.rerender(
    <AskWorkspace datasetId="00000000-0000-0000-0000-000000000000" />,
  );
  expect(screen.queryByRole("article", { name: "Your message" })).toBeNull();
  expect(screen.getByLabelText("Your question")).toHaveValue("");
});
it("renders hostile text literally", () => {
  render(
    <AskAnswer
      answer={{ ...answer, question: '<img src=x onerror="alert(1)">' }}
      choose={vi.fn()}
    />,
  );
  expect(document.querySelector("img")).toBeNull();
  expect(screen.getByText('<img src=x onerror="alert(1)">')).toBeVisible();
});
