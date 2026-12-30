import { AppShell } from "@/components/app-shell";
import { WorkspaceDocuments } from "@/components/documents/workspace-documents";

export default function DocumentsPage() {
  return (
    <AppShell active="documents">
      <WorkspaceDocuments />
    </AppShell>
  );
}
