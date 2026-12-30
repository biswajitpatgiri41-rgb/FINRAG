import { AppShell } from "@/components/app-shell";
import { WorkspaceDashboard } from "@/components/dashboard/workspace-dashboard";

export default function DashboardPage() {
  return (
    <AppShell active="dashboard">
      <WorkspaceDashboard />
    </AppShell>
  );
}
