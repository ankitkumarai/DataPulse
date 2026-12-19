import Link from "next/link";
import { ArrowRight, Fingerprint, Layers3, ScanLine } from "lucide-react";
import { DatasetList } from "@/components/datasets";
import { Upload } from "@/components/upload";
import { Section } from "@/components/ui";

export default function Home() {
  return (
    <>
      <div className="home-hero">
        <div className="home-heading">
          <p className="eyebrow">YOUR DATA, UNDERSTOOD</p>
          <h1>
            From raw data.
            <br />
            <span>To a clearer picture.</span>
          </h1>
          <p className="hero-copy">
            AI-powered automated data analysis.
            <br />
            Explore the structure, find the patterns, and understand the
            evidence.
          </p>
          <div className="home-tags">
            <span>
              <Fingerprint size={15} />
              Evidence-backed insights
            </span>
            <span>
              <Layers3 size={15} />
              CSV & Excel
            </span>
            <span>
              <ScanLine size={15} />
              Original data preserved
            </span>
          </div>
        </div>
        <Upload />
      </div>
      <section className="workflow home-workflow">
        <p className="eyebrow">A THOUGHTFUL WORKFLOW</p>
        <h2>Less preparation. More understanding.</h2>
        <ol>
          {[
            ["Upload", "Bring your CSV or Excel dataset."],
            [
              "Profile & review",
              "See its structure, quality, and proposed cleaning.",
            ],
            ["Analyze", "Explore descriptive statistics and generated charts."],
            [
              "Understand",
              "Read grounded insights and your analytical report.",
            ],
          ].map(([title, text], i) => (
            <li key={title}>
              <span className="step-number">0{i + 1}</span>
              <div>
                <h3>{title}</h3>
                <p className="muted">{text}</p>
              </div>
            </li>
          ))}
        </ol>
      </section>
      <Section
        title="Recent datasets"
        description="Pick up where your exploration left off."
      >
        <div className="section-action">
          <Link href="/datasets">
            View all datasets <ArrowRight size={15} />
          </Link>
        </div>
        <DatasetList recent />
      </Section>
    </>
  );
}
