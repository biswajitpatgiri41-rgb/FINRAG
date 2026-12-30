type StatusTone = "good" | "warning" | "error" | "neutral" | "info";

const statusTones: Record<string, StatusTone> = {
  READY: "good",
  SUCCEEDED: "good",
  healthy: "good",
  PROCESSING: "info",
  INDEXING: "info",
  QUEUED: "info",
  UPLOADED: "neutral",
  VALIDATING: "info",
  FAILED: "error",
  unhealthy: "error",
  unavailable: "warning",
};

export function StatusBadge({ value }: { value: string }) {
  const tone = statusTones[value] ?? "neutral";
  return <span className={`status-badge status-badge--${tone}`}>{value.replaceAll("_", " ")}</span>;
}
