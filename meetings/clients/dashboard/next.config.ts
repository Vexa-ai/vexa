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
  async rewrites() {
    return [
      {
        source: "/ws",
        destination: `${VEXA_API_URL}/ws`,
      },
    ];
  },
  // #1969: anti-framing headers on every dashboard page and API route.
  // Next prefixes these sources with basePath on its own.
  async headers() {
    const antiFraming = [
      { key: "X-Frame-Options", value: "DENY" },
      { key: "Content-Security-Policy", value: "frame-ancestors 'none'" },
    ];
    // The one page shown in a frame, by the dashboard itself: the noVNC client of a
    // sign-in browser. It loads its own files and opens a socket here, no more.
    const liveView = [
      { key: "X-Frame-Options", value: "SAMEORIGIN" },
      {
        key: "Content-Security-Policy",
        value: [
          "default-src 'self'",
          "script-src 'self'",
          "style-src 'self' 'unsafe-inline'",
          "img-src 'self' data: blob:",
          "font-src 'self'",
          "connect-src 'self'",
          "worker-src 'self' blob:",
          "object-src 'none'",
          "base-uri 'self'",
          "form-action 'none'",
          "frame-ancestors 'self'",
        ].join("; "),
      },
    ];
    return [
      { source: "/", headers: antiFraming },
      { source: "/:path*", headers: antiFraming },
      // Last: for the same header the later rule holds.
      { source: "/api/vexa/bot-accounts/sessions/:id([0-9a-f]{32})/view/:path*", headers: liveView },
    ];
  },
  // /docs and everything under it lead to the documentation site.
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
