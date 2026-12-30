import type { Metadata } from "next";
import type { ReactNode } from "react";
import "@fontsource-variable/ibm-plex-sans";
import "@fontsource/ibm-plex-mono/400.css";
import "../styles/globals.css";

export const metadata: Metadata = {
  title: {
    default: "FINRAG — Financial Research",
    template: "%s — FINRAG",
  },
  description: "Evidence-backed financial document research and analysis.",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
