import { DatasetPage } from "@/components/dataset-page";
export default async function OverviewPage({
  params,
}: {
  params: Promise<{ datasetId: string }>;
}) {
  const { datasetId } = await params;
  return <DatasetPage id={datasetId} tab="overview" />;
}
