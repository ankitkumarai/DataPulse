import type { ReactNode } from "react";
import { AlertCircle, ArrowRight, Database, RefreshCw } from "lucide-react";
import { ApiError } from "@/lib/api";
import { label } from "@/lib/format";

export function Badge({
  children,
  tone = "neutral",
}: {
  children: ReactNode;
  tone?: string;
}) {
  return <span className={`badge tone-${tone}`}>{children}</span>;
}
export function Severity({ value }: { value: string }) {
  return (
    <Badge
      tone={
        ["critical", "important", "poor"].includes(value)
          ? "danger"
          : ["warning", "needs_attention", "review"].includes(value)
            ? "warning"
            : ["good", "excellent", "apply"].includes(value)
              ? "success"
              : "neutral"
      }
    >
      {label(value)}
    </Badge>
  );
}
export function PageTitle({
  eyebrow,
  title,
  description,
  action,
}: {
  eyebrow?: string;
  title: string;
  description?: string;
  action?: ReactNode;
}) {
  return (
    <header className="page-title">
      <div>
        {eyebrow && <p className="eyebrow">{eyebrow}</p>}
        <h1>{title}</h1>
        {description && <p className="muted">{description}</p>}
      </div>
      {action}
    </header>
  );
}
export function Section({
  title,
  description,
  children,
  id,
}: {
  title: string;
  description?: string;
  children: ReactNode;
  id?: string;
}) {
  return (
    <section className="section" id={id}>
      <div className="section-heading">
        <h2>{title}</h2>
        {description && <p className="muted">{description}</p>}
      </div>
      {children}
    </section>
  );
}
export function Stat({
  label: name,
  value,
  detail,
}: {
  label: string;
  value: ReactNode;
  detail?: string;
}) {
  return (
    <div className="stat">
      <span className="stat-label">{name}</span>
      <strong>{value}</strong>
      {detail && <span className="muted small">{detail}</span>}
    </div>
  );
}
export function Loading({
  message = "Loading your dataset…",
}: {
  message?: string;
}) {
  return (
    <div role="status" aria-live="polite" className="loading">
      <span className="spinner" />
      {message}
      <div className="skeleton" />
      <div className="skeleton short" />
    </div>
  );
}
export function ErrorState({
  error,
  retry,
}: {
  error: unknown;
  retry?: () => void;
}) {
  return (
    <div className="notice error" role="alert">
      <AlertCircle size={20} />
      <div>
        <strong>We couldn’t complete that request</strong>
        <p>
          {error instanceof ApiError
            ? error.message
            : "Something went wrong. Please try again."}
        </p>
        {retry && (
          <button className="button secondary" onClick={retry}>
            <RefreshCw size={15} />
            Retry
          </button>
        )}
      </div>
    </div>
  );
}
export function Empty({
  title,
  children,
}: {
  title: string;
  children?: ReactNode;
}) {
  return (
    <div className="empty">
      <Database size={24} strokeWidth={1.5} />
      <h3>{title}</h3>
      <p className="muted">{children}</p>
    </div>
  );
}
export function DataTable({
  headers,
  children,
  caption,
}: {
  headers: string[];
  children: ReactNode;
  caption: string;
}) {
  return (
    <div
      className="table-scroll"
      tabIndex={0}
      role="region"
      aria-label={caption}
    >
      <table>
        <caption className="sr-only">{caption}</caption>
        <thead>
          <tr>
            {headers.map((header) => (
              <th scope="col" key={header}>
                {header}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>{children}</tbody>
      </table>
    </div>
  );
}
export function Evidence({
  value,
  title = "Evidence",
}: {
  value: unknown;
  title?: string;
}) {
  return (
    <details className="evidence">
      <summary>
        {title}
        <ArrowRight size={14} />
      </summary>
      <pre>{JSON.stringify(value, null, 2)}</pre>
    </details>
  );
}
export function Percent({ value }: { value: number }) {
  return (
    <span className="percent">
      <span>{value}%</span>
      <span className="meter" aria-hidden="true">
        <span style={{ width: `${Math.max(0, Math.min(100, value))}%` }} />
      </span>
    </span>
  );
}
