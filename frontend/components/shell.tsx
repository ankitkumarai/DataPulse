"use client";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { Brand } from "./brand";
import { ArrowUpRight } from "lucide-react";
import { SWRConfig } from "swr";
import type { ReactNode } from "react";

export function Shell({ children }: { children: ReactNode }) {
  const datasetWorkspace = /^\/datasets\/[^/]+/.test(usePathname());
  return (
    <SWRConfig value={{ shouldRetryOnError: false }}>
      <a href="#main" className="skip">
        Skip to content
      </a>
      <div
        className={`app-shell ${datasetWorkspace ? "has-dataset-sidebar" : ""}`}
      >
        <div className="workspace">
          {!datasetWorkspace && (
            <header className="topbar">
              <Brand />
              <Link href="/#upload" className="topbar-upload">
                Upload dataset <ArrowUpRight size={15} />
              </Link>
            </header>
          )}
          <main id="main" tabIndex={-1}>
            {children}
          </main>
        </div>
      </div>
    </SWRConfig>
  );
}
