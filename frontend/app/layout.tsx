import type { Metadata } from "next";
import type { ReactNode } from "react";
import { Shell } from "@/components/shell";
import "./globals.css";

export const metadata: Metadata = {
  title: {
    default: "DataForge-AI · Analytics workspace",
    template: "%s · DataForge-AI",
  },
  description:
    "Understand your datasets with evidence-backed profiles, quality assessments, visualizations and insights.",
};
export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en">
      <body>
        <Shell>{children}</Shell>
      </body>
    </html>
  );
}
