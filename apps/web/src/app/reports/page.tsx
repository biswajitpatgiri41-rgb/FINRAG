import { AppShell } from "@/components/app-shell";
import { UnavailablePanel } from "@/components/unavailable-panel";

export default function ReportsPage() {
  return (
    <AppShell active="reports">
      <div className="page-stack">
        <div className="page-heading">
          <div>
            <p className="page-kicker">Verified outputs</p>
            <h1>Reports</h1>
            <p className="page-description">
              Research reports will be listed with their evidence and conversation provenance.
            </p>
          </div>
        </div>
        <UnavailablePanel
          title="Report storage is not available"
          description="There is no reports listing or artifact endpoint in the current API. This screen will not invent report records."
        />
      </div>
    </AppShell>
  );
}
