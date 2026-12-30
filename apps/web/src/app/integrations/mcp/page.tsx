import { AppShell } from "@/components/app-shell";
import { MCPIntegrationPanel } from "@/components/mcp/mcp-integration-panel";

export default function McpIntegrationPage() {
  return (
    <AppShell active="integrations">
      <MCPIntegrationPanel />
    </AppShell>
  );
}
