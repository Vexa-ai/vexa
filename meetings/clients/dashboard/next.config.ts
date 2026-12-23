import type { NextConfig } from "next";
import path from "path";
import fs from "fs";

const normalizeBasePath = (value?: string) => {
  if (!value) return "";
  const trimmed = value.trim();
  if (!trimmed) return "";
  return trimmed.startsWith("/") ? trimmed : `/${trimmed}`;
};

const basePath = normalizeBasePath(process.env.NEXT_PUBLIC_BASE_PATH);

// Read version from vexa monorepo root VERSION file
function getVersion(): string {
  const candidates = [
    path.resolve(__dirname, "../../../VERSION"),       // meetings/clients/dashboard -> vexa root
    path.resolve(__dirname, "VERSION"),              // local fallback
  ];
  for (const p of candidates) {
    try {
      return fs.readFileSync(p, "utf-8").trim();
    } catch {}
  }
  return "dev";
}

const VEXA_API_URL = process.env.VEXA_API_URL;
if (!VEXA_API_URL) {
  throw new Error("VEXA_API_URL is required: dashboard rewrites must use the release/deploy SSOT, not a baked fallback");
}

const nextConfig: NextConfig = {
  // Only use standalone output for production builds
  ...(process.env.NODE_ENV === 'production' ? { output: 'standalone' } : {}),
  ...(basePath ? { basePath, assetPrefix: basePath } : {}),
  // Ensure Turbopack uses this project as root
  // (avoids picking a parent lockfile and serving nothing)
  turbopack: {
    root: path.resolve(__dirname),
  },
  // src/proxy.ts sees every request, and Next.js cuts a request body off at this
  // size when a proxy is present (10 MB by default). Leave room for large files
  // and transcripts sent by signed-in users.
  experimental: {
    proxyClientMaxBodySize: "50mb",
  },
  // The dashboard serves no optimized images, so the image carries no sharp (see the Dockerfile).
  images: { unoptimized: true },
  // Expose app version from vexa VERSION file at build time
  env: {
    NEXT_PUBLIC_APP_VERSION: getVersion(),
  },
  // Allow dev access from nginx-proxied domains
  allowedDevOrigins: ["https://dashboard.dev.vexa.ai"],
  // A rewrite that reaches a service must be listed in SERVICE_REWRITES in
  // src/lib/access.ts, so that it needs a session like the API routes do.
  // Proxy /b/ routes to the agentic gateway for VNC/CDP (supports WebSocket upgrade)
  async rewrites() {
    return [
      {
        source: "/b/:path*",
        destination: `${VEXA_API_URL}/b/:path*`,
      },
      {
        source: "/ws",
        destination: `${VEXA_API_URL}/ws`,
      },
    ];
  },
  // #1969: anti-framing headers on every dashboard page and API route.
  // NOT the /b/ proxy: the dashboard frames its own noVNC page there
  // (withBasePath("/b/...")) when the runtime apiUrl is empty.
  // Next prefixes these sources with basePath on its own.
  async headers() {
    const antiFraming = [
      { key: "X-Frame-Options", value: "DENY" },
      { key: "Content-Security-Policy", value: "frame-ancestors 'none'" },
    ];
    return [
      { source: "/", headers: antiFraming },
      { source: "/:path((?!b(?:/|$)).*)", headers: antiFraming },
    ];
  },
  // v0.10.5.3 Pack D-2: redirect dashboard's internal /docs/* to canonical
  // docs.vexa.ai. Anyone landing on dashboard.vexa.ai/docs (typed in URL bar
  // or external link) goes to the unified docs site. The internal docs pages
  // under src/app/docs/ remain in the codebase for now (decoupling them is
  // a larger cleanup — out of scope for this surgical patch); they are no
  // longer reachable at runtime via standard navigation.
  async redirects() {
    const docsBase = process.env.NEXT_PUBLIC_DOCS_URL || "https://docs.vexa.ai";
    return [
      {
        source: "/docs",
        destination: docsBase,
        permanent: true,
      },
      {
        source: "/docs/:path*",
        destination: `${docsBase}/:path*`,
        permanent: true,
      },
    ];
  },
};

export default nextConfig;
