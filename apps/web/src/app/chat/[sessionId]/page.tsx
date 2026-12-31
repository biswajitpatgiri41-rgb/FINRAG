import { AppShell } from "@/components/app-shell";
import { ResearchWorkspace } from "@/components/research/research-workspace";

export default async function ChatSessionPage({
  params,
}: {
  params: Promise<{ sessionId: string }>;
}) {
  const { sessionId } = await params;
  return (
    <AppShell active="research">
      <ResearchWorkspace conversationId={sessionId} />
    </AppShell>
  );
}
