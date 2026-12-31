import type { EvidenceCitation } from "@/lib/api";

export function researchMarkdown(
  title: string,
  answer: string,
  citations: EvidenceCitation[],
): string {
  const sources =
    citations.length > 0
      ? citations
          .map((citation, index) => {
            const section = citation.section ? `, ${citation.section}` : "";
            return `${index + 1}. ${citation.document_title} (v${citation.document_version}), p. ${citation.page_number}${section}`;
          })
          .join("\n")
      : "No verified citations were returned.";
  return `# ${title}\n\n${answer}\n\n## Verified sources\n\n${sources}\n`;
}

export function downloadResearchMarkdown(
  title: string,
  answer: string,
  citations: EvidenceCitation[],
): void {
  const contents = researchMarkdown(title, answer, citations);
  const url = URL.createObjectURL(new Blob([contents], { type: "text/markdown;charset=utf-8" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = `${
    title
      .trim()
      .replace(/[^a-z0-9-_]+/gi, "-")
      .replace(/^-|-$/g, "") || "finrag-research"
  }.md`;
  link.click();
  URL.revokeObjectURL(url);
}
