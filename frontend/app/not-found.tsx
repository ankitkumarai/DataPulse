import Link from "next/link";
import { Empty } from "@/components/ui";
export default function NotFound() {
  return (
    <Empty title="This page isn’t available">
      Return to <Link href="/datasets">Datasets</Link> to open a workspace.
    </Empty>
  );
}
