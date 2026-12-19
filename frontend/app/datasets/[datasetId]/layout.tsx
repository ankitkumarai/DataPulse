import type { ReactNode } from "react";
import { DatasetContext } from "@/components/dataset-context";
export default async function DatasetLayout({
  params,
  children,
}: {
  params: Promise<{ datasetId: string }>;
  children: ReactNode;
}) {
  const { datasetId } = await params;
  return <DatasetContext id={datasetId}>{children}</DatasetContext>;
}
