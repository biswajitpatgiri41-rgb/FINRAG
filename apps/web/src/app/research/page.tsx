import { Search } from "lucide-react";
import Link from "next/link";

import { AppShell } from "@/components/app-shell";
import { UnavailablePanel } from "@/components/unavailable-panel";

export default function ResearchPage() {
  return (
    <AppShell active="research">
      <div className="page-stack">
        <div className="page-heading">
          <div>
            <p className="page-kicker">Evidence-backed analysis</p>
            <h1>Research</h1>
            <p className="page-description">
              Ask questions across authorized filings and trace each finding to its source.
            </p>
          </div>
          <span className="heading-symbol" aria-hidden="true">
            <Search size={20} />
          </span>
        </div>
        <UnavailablePanel
          title="Research conversations are not connected yet"
          description="The API does not expose conversation creation, multi-turn history, or streaming responses. No sample answer is shown. This workspace is ready to use the research API when it is implemented."
        />
        <section className="research-start">
          <div>
            <h2>Before you begin</h2>
            <p>
              Add source documents to the selected workspace. Their upload and indexing states are
              available in the document library.
            </p>
          </div>
          <Link className="text-link" href="/documents">
            Open documents
          </Link>
        </section>
      </div>
    </AppShell>
  );
}
