import { AppShell } from "@/components/app-shell";
import { UnavailablePanel } from "@/components/unavailable-panel";

export default function ResearchHistoryPage() {
  return (
    <AppShell active="history">
      <div className="page-stack">
        <div className="page-heading">
          <div>
            <p className="page-kicker">Past work</p>
            <h1>Research history</h1>
            <p className="page-description">
              Saved conversations and their evidence will be available here.
            </p>
          </div>
        </div>
        <UnavailablePanel
          title="Conversation history is not available"
          description="The current API does not expose conversation search or history endpoints. No placeholder sessions are displayed."
        />
      </div>
    </AppShell>
  );
}
