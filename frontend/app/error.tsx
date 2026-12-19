"use client";
import { ErrorState } from "@/components/ui";
export default function PageError({ reset }: { reset: () => void }) {
  return <ErrorState error={null} retry={reset} />;
}
