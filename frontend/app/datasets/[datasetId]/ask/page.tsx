import { AskWorkspace } from "@/components/ask-workspace";
export default async function Page({
  params,
}: {
  params: Promise<{ datasetId: string }>;
}) {
  const { datasetId } = await params;
  return <AskWorkspace key={datasetId} datasetId={datasetId} />;
}
