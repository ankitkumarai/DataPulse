import { DashboardWorkspace } from "@/components/dashboard-workspace";
export default async function Page({
  params,
  searchParams,
}: {
  params: Promise<{ datasetId: string; dashboardId: string }>;
  searchParams: Promise<{ edit?: string }>;
}) {
  const { datasetId, dashboardId } = await params;
  const { edit } = await searchParams;
  return (
    <DashboardWorkspace
      datasetId={datasetId}
      dashboardId={dashboardId}
      initiallyEditing={edit === "1"}
    />
  );
}
