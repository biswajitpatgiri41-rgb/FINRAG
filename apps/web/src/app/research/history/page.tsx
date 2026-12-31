import { AppShell } from "@/components/app-shell";
import { ResearchHistory } from "@/components/research/research-history";

export default function ResearchHistoryPage() {
  return (
    <AppShell active="history">
      <ResearchHistory />
    </AppShell>
  );
}
