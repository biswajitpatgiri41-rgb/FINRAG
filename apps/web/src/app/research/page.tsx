import { AppShell } from "@/components/app-shell";
import { ResearchWorkspace } from "@/components/research/research-workspace";

export default function ResearchPage() {
  return (
    <AppShell active="research">
      <ResearchWorkspace />
    </AppShell>
  );
}
