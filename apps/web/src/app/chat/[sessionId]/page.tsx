import { AppShell } from "@/components/app-shell";
import { UnavailablePanel } from "@/components/unavailable-panel";

export default function ChatSessionPage() {
  return (
    <AppShell active="research">
      <div className="page-stack">
        <div className="page-heading">
          <div>
            <p className="page-kicker">Research session</p>
            <h1>Conversation</h1>
          </div>
        </div>
        <UnavailablePanel
          title="This conversation cannot be loaded"
          description="The current API has no conversation restore or message-history endpoint. The session was not fabricated."
        />
      </div>
    </AppShell>
  );
}
