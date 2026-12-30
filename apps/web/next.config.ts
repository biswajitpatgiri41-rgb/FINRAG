import type { NextConfig } from "next";
import path from "node:path";

const nextConfig: NextConfig = {
  output: "standalone",
  poweredByHeader: false,
  // Keep Next.js tracing inside this standalone FINRAG monorepo instead of
  // inferring the unrelated Python_programs parent workspace as its root.
  outputFileTracingRoot: path.resolve(process.cwd(), "../.."),
};

export default nextConfig;
