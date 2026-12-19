import { DatasetList } from "@/components/datasets";
import { Upload } from "@/components/upload";
import { PageTitle, Section } from "@/components/ui";
export default function DatasetsPage() {
  return (
    <>
      <PageTitle
        eyebrow="WORKSPACE"
        title="Your datasets"
        description="A home for your data. A starting point for every insight."
        action={
          <a className="button primary" href="#upload">
            Upload dataset ↗
          </a>
        }
      />
      <Section title="Dataset library">
        <DatasetList />
      </Section>
      <Upload />
    </>
  );
}
