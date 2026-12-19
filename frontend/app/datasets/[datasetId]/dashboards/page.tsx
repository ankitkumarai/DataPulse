import { DashboardList } from "@/components/dashboard-list";
export default async function Page({
  params,
}: {
  params: Promise<{ datasetId: string }>;
}) {
  const { datasetId } = await params;
  return <DashboardList datasetId={datasetId} />;
}
