import { notFound } from "next/navigation";
import { DatasetPage } from "@/components/dataset-page";
import { datasetTabs, type DatasetTab } from "@/lib/routes";
export default async function AnalyticalPage({
  params,
}: {
  params: Promise<{ datasetId: string; section: string }>;
}) {
  const { datasetId, section } = await params;
  if (
    !(datasetTabs as readonly string[]).includes(section) ||
    section === "overview"
  )
    notFound();
  return <DatasetPage id={datasetId} tab={section as DatasetTab} />;
}
