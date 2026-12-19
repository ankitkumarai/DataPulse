export const label = (value: string) => value.replaceAll("_", " ");
export function number(value: number | null | undefined): string {
  return value == null
    ? "Not assessed"
    : value.toLocaleString("en-US", { maximumFractionDigits: 6 });
}
export function bytes(value: number): string {
  return value >= 1_048_576
    ? `${(value / 1_048_576).toFixed(1)} MB`
    : `${(value / 1024).toFixed(1)} KB`;
}
export function date(value: string): string {
  const parsed = new Date(value);
  return Number.isNaN(parsed.valueOf())
    ? "Unknown date"
    : parsed.toLocaleDateString("en-US", {
        month: "short",
        day: "numeric",
        year: "numeric",
        timeZone: "UTC",
      });
}
