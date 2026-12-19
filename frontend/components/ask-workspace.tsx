"use client";
import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { SendHorizontal } from "lucide-react";
import { askDataset, type AskResult } from "@/lib/ask-api";
import { useResource } from "@/lib/data";
import { askSuggestions } from "@/lib/ask-suggestions";
import { ApiError } from "@/lib/api";
import { label, number } from "@/lib/format";
import { Badge, DataTable, ErrorState, Section, Stat } from "./ui";
import { ChartCard } from "./charts-view";

function cell(value: string | number | boolean | null) {
  return value == null
    ? "Not available"
    : typeof value === "number"
      ? number(value)
      : String(value);
}
export function AskAnswer({
  answer,
  choose,
  showQuestion = true,
  chartPrefix = "ask-chart",
  compact = false,
}: {
  answer: AskResult;
  choose: (question: string) => void;
  showQuestion?: boolean;
  chartPrefix?: string;
  compact?: boolean;
}) {
  return (
    <div
      className={`ask-answer${compact ? " ask-answer-compact" : ""}`}
      data-status={answer.status}
      aria-live="polite"
    >
      <Section
        title={
          answer.status === "clarification"
            ? "Clarify your question"
            : answer.status === "unsupported"
              ? "Not supported"
              : "Answer"
        }
      >
        {showQuestion && <p className="ask-question">{answer.question}</p>}
        {!compact && <Badge>{label(answer.status)}</Badge>}
        <p>{answer.summary}</p>
        {!compact && answer.intent && (
          <p className="small muted">
            Operation: {label(answer.intent.operation)}
            {"aggregation" in answer.intent &&
              ` · ${answer.intent.aggregation}`}
          </p>
        )}
        {answer.clarification_options.length > 0 && (
          <div className="ask-examples">
            {answer.clarification_options.map((option) => (
              <button
                className="button secondary"
                key={option}
                onClick={() => choose(option)}
              >
                {option}
              </button>
            ))}
          </div>
        )}
        {Object.keys(answer.values).length > 0 && (
          <div className={compact ? "ask-values" : "stats"}>
            {Object.entries(answer.values).map(([key, value]) =>
              compact ? (
                <p key={key}>
                  {label(key)}: <strong>{cell(value)}</strong>
                </p>
              ) : (
                <Stat key={key} label={label(key)} value={cell(value)} />
              ),
            )}
          </div>
        )}
        {answer.table && (
          <DataTable
            headers={answer.table.columns.map(label)}
            caption="Ask DataForge-AI result"
          >
            {answer.table.rows.map((row, i) => (
              <tr key={i}>
                {row.map((value, j) => (
                  <td key={j}>{cell(value)}</td>
                ))}
              </tr>
            ))}
          </DataTable>
        )}
        {answer.table && !answer.table.rows.length && (
          <p>No eligible results were found.</p>
        )}
        {answer.chart && (
          <ChartCard chart={answer.chart} idPrefix={chartPrefix} />
        )}
        {answer.warnings.map((warning) => (
          <p className="notice" key={warning}>
            {warning}
          </p>
        ))}
      </Section>
      {answer.evidence.length > 0 && (
        <details
          className="ask-evidence-details"
          open={compact ? undefined : true}
        >
          <summary>View evidence</summary>
          <Section
            title="Evidence"
            description="Sources for the selected dataset’s stored original."
          >
            {answer.evidence.map((item, index) => (
              <div className="ask-evidence" key={index}>
                <Link
                  href={`/datasets/${answer.dataset_id}/${{ profile: "profile", quality: "quality", eda: "eda", visualization: "visualizations", dataset_computation: "profile" }[item.source]}`}
                >
                  {label(item.source)}
                </Link>
                <p>{item.description}</p>
                {item.columns.length > 0 && (
                  <p>Columns: {item.columns.join(", ")}</p>
                )}
                {item.valid_observations != null && (
                  <p>Valid observations: {number(item.valid_observations)}</p>
                )}
                <p className="small muted">
                  Dataset: {item.dataset_id} · {item.artifact_version}
                </p>
              </div>
            ))}
          </Section>
        </details>
      )}
      {!["disabled", "not_needed", "applied"].includes(
        answer.execution_metadata.provider_status,
      ) && (
        <p className="small muted">
          The optional language provider was unavailable or its intent was
          rejected. Only validated results are shown.
        </p>
      )}
    </div>
  );
}

export function AskWorkspace({ datasetId }: { datasetId: string }) {
  return <AskChat key={datasetId} datasetId={datasetId} />;
}

type Turn = {
  id: number;
  question: string;
  answer: AskResult | null;
  error: unknown;
  sentAt: number;
  answeredAt?: number;
};

function AskChat({ datasetId }: { datasetId: string }) {
  const { data: profile } = useResource(datasetId, "profile");
  const examples = askSuggestions(
    profile?.dataset_id === datasetId ? profile : undefined,
  );
  const [question, setQuestion] = useState("");
  const [turns, setTurns] = useState<Turn[]>([]);
  const [busy, setBusy] = useState(false);
  const nextId = useRef(0);
  const conversation = useRef<HTMLDivElement>(null);
  const active = useRef<AbortController | null>(null);
  const input = useRef<HTMLTextAreaElement>(null);
  useEffect(() => () => active.current?.abort(), []);
  useEffect(() => {
    const panel = conversation.current;
    panel?.scrollTo?.({ top: panel.scrollHeight, behavior: "smooth" });
  }, [turns]);
  function choose(value: string) {
    setQuestion(value);
    input.current?.focus();
  }
  async function submit(retry?: Turn) {
    const text = retry?.question ?? question.trim();
    if (active.current || !text) return;
    const turn: Turn = {
      id: retry?.id ?? nextId.current++,
      question: text,
      answer: null,
      error: null,
      sentAt: retry?.sentAt ?? Date.now(),
    };
    const controller = new AbortController();
    active.current = controller;
    setBusy(true);
    setTurns((previous) =>
      retry
        ? previous.map((item) => (item.id === turn.id ? turn : item))
        : [...previous, turn].slice(-20),
    );
    try {
      const result = await askDataset(datasetId, text, controller.signal);
      if (!controller.signal.aborted) {
        if (result.status === "error") throw new ApiError(500, result.summary);
        setTurns((previous) =>
          previous.map((item) =>
            item.id === turn.id
              ? { ...item, answer: result, answeredAt: Date.now() }
              : item,
          ),
        );
        if (!retry) setQuestion("");
      }
    } catch (failure) {
      if (!controller.signal.aborted)
        setTurns((previous) =>
          previous.map((item) =>
            item.id === turn.id ? { ...item, error: failure } : item,
          ),
        );
    } finally {
      active.current = null;
      if (!controller.signal.aborted) setBusy(false);
    }
  }
  return (
    <>
      <div className="ask-chat">
        <div
          ref={conversation}
          className="ask-conversation"
          role="region"
          aria-label="Conversation"
        >
          {turns.length === 0 && (
            <div className="ask-chat-welcome">
              <h2>What would you like to understand?</h2>

              {turns.length === 0 && (
                <div className="ask-examples" aria-label="Example questions">
                  {examples.map((example) => (
                    <button
                      className="button secondary"
                      key={example}
                      disabled={busy}
                      onClick={() => choose(example)}
                    >
                      {example}
                    </button>
                  ))}
                </div>
              )}
            </div>
          )}
          {turns.map((turn) => (
            <div className="ask-turn" key={turn.id}>
              <article
                className="ask-message ask-message-user"
                aria-label="Your message"
              >
                <p>{turn.question}</p>
                <time
                  className="ask-time"
                  dateTime={new Date(turn.sentAt).toISOString()}
                >
                  {new Date(turn.sentAt).toLocaleTimeString([], {
                    hour: "2-digit",
                    minute: "2-digit",
                  })}
                </time>
              </article>
              <article
                className="ask-message ask-message-assistant"
                aria-label="DataForge-AI response"
                aria-busy={!turn.answer && turn.error == null}
              >
                {turn.answer ? (
                  <AskAnswer
                    answer={turn.answer}
                    choose={choose}
                    showQuestion={false}
                    compact
                    chartPrefix={`ask-chart-${turn.id}`}
                  />
                ) : turn.error != null ? (
                  <ErrorState
                    error={turn.error}
                    retry={busy ? undefined : () => void submit(turn)}
                  />
                ) : (
                  <p className="ask-typing" role="status">
                    Preparing your answer…
                  </p>
                )}
                {turn.answeredAt && (
                  <time
                    className="ask-time"
                    dateTime={new Date(turn.answeredAt).toISOString()}
                  >
                    {new Date(turn.answeredAt).toLocaleTimeString([], {
                      hour: "2-digit",
                      minute: "2-digit",
                    })}
                  </time>
                )}
              </article>
            </div>
          ))}
        </div>
        <div className="ask-composer">
          <form
            onSubmit={(event) => {
              event.preventDefault();
              void submit();
            }}
            className="ask-form"
          >
            <label className="sr-only" htmlFor="ask-question">
              Your question
            </label>
            <textarea
              ref={input}
              id="ask-question"
              value={question}
              onChange={(event) => setQuestion(event.target.value)}
              maxLength={1000}
              rows={1}
              onKeyDown={(event) => {
                if (
                  event.key === "Enter" &&
                  !event.shiftKey &&
                  !event.nativeEvent.isComposing
                ) {
                  event.preventDefault();
                  void submit();
                }
              }}
              required
              disabled={busy}
              aria-describedby="ask-help"
              placeholder="Type your message here…"
            />
            <span id="ask-help" className="sr-only">
              Enter to send. Shift+Enter for a new line. Up to 1,000 characters.
            </span>
            <button
              className="ask-send"
              type="submit"
              disabled={busy || !question.trim()}
              aria-busy={busy}
              aria-label={busy ? "Analyzing…" : "Ask question"}
            >
              <SendHorizontal size={20} aria-hidden="true" />
            </button>
          </form>
        </div>
      </div>
    </>
  );
}
