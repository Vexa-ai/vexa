/** The ONE proxy — a single catch-all that forwards every /api/* call to the right backend,
 *  keeping hosts + keys server-side. It replaces the ~9 near-identical thin route files.
 *
 *  Path-based routing (the architecture seam — two domains behind ONE authenticated edge, the gateway):
 *    • meetings · transcripts · bots  → the gateway ROOT paths (/meetings, /transcripts/{…}, /bots),
 *      where meeting-api is fronted.
 *    • everything else (chat · sessions · routines · workspace · models · …) → the gateway's /agent/*
 *      prefix, where agent-api is fronted.
 *  BOTH carry the per-user X-API-Key (the cookie token; nothing for an anonymous request unless
 *  zero-login is on). The gateway resolves it → user and injects X-User-Id downstream, so agent-api derives `subject` from identity
 *  (the client never sends one — P20 scope). The terminal never reaches agent-api directly.
 *
 *  Carries through: the path after /api/, the query string, the request body, and the upstream
 *  status + JSON. SSE (/api/chat, /api/meeting/stream) and the workspace KG reader (/api/workspace/[...seg])
 *  stay as their own files — they need streaming / segment-specific shaping (all → the gateway).
 */
import type { NextRequest } from "next/server";
import { resolveApiKey } from "../proxyAuth";
import { MEETINGS_DOMAIN, refusedInMeetingsMode } from "../proxyMode";

export const dynamic = "force-dynamic";

const GATEWAY_URL = (process.env.GATEWAY_URL || "http://127.0.0.1:18056").replace(/\/$/, "");

/** Image types the proxy passes through as bytes. Never SVG (it can carry script). */
/** The one route whose SVG may reach the browser as an image: a workspace's image, which agent-api
 *  rebuilt from an allowlist (no script, handlers, foreignObject or external references) before
 *  storing it. Still served under the sandbox CSP below. */
const SANITISED_SVG_ROUTE = /^workspaces\/[^/]+\/identity\/icon$/;
const RASTER_TYPES = new Set(["image/png", "image/jpeg", "image/webp", "image/gif", "image/x-icon", "image/vnd.microsoft.icon"]);

// Two domains behind ONE authenticated edge (the gateway):
//   • meetings · transcripts · bots  → the gateway ROOT (/meetings, …) — meeting-api behind it.
//   • everything else (chat · sessions · routines · workspace · models · …) → the gateway's /agent/*
//     prefix — agent-api behind it.
// BOTH carry the per-user X-API-Key; the gateway resolves it → user and injects X-User-Id downstream,
// so the client never sends a `subject` (scope is server-derived — P20). agent-api is never reached directly.
// MEETINGS_DOMAIN (the meetings-vs-agent split) lives in ../proxyMode — shared with the meetings-only gate.

/** Resolve the upstream URL + headers for a captured /api/<path...> request. Every call carries the
 *  per-user X-API-Key (the cookie token; nothing for an anonymous request unless zero-login is on)
 *  to the single gateway edge. */
async function upstreamFor(path: string, search: string): Promise<{ url: string; headers: HeadersInit }> {
  const base = MEETINGS_DOMAIN.test(path) ? `${GATEWAY_URL}/${path}` : `${GATEWAY_URL}/agent/${path}`;
  return { url: `${base}${search}`, headers: { "X-API-Key": await resolveApiKey() } };
}

async function forward(req: NextRequest, params: Promise<{ path: string[] }>): Promise<Response> {
  const { path } = await params;
  const joined = path.join("/");
  // Meetings-only mode (NEXT_PUBLIC_TERMINAL_MODE=meetings): the agent branch is refused at the edge —
  // hiding the surfaces client-side is not enough, a hand-crafted request must not reach agent-api.
  if (refusedInMeetingsMode(joined)) {
    return new Response(JSON.stringify({ error: "not_found", detail: "agent endpoints are disabled in meetings mode" }), { status: 404, headers: { "Content-Type": "application/json" } });
  }
  const { url, headers } = await upstreamFor(joined, req.nextUrl.search);

  const range = req.headers?.get("range");
  if (range && joined.startsWith("recordings/")) (headers as Record<string, string>)["Range"] = range;
  const init: RequestInit = { method: req.method, headers: { ...headers }, cache: "no-store" };
  if (req.method !== "GET" && req.method !== "DELETE") {
    const body = await req.text();
    if (body) {
      init.body = body;
      (init.headers as Record<string, string>)["Content-Type"] = "application/json";
    }
  }

  try {
    const upstream = await fetch(url, init);
    const contentType = upstream.headers.get("Content-Type") || "";
    if (contentType.includes("text/event-stream")) {
      return new Response(upstream.body, {
        status: upstream.status,
        headers: {
          "Content-Type": "text/event-stream",
          "Cache-Control": "no-cache",
          "Connection": "keep-alive",
          "X-Accel-Buffering": "no",
        },
      });
    }

    // 204/205/304 are null-body statuses: new Response(body, …) throws for them (undici),
    // which would land in the catch below and turn a successful DELETE into a 502.
    if (upstream.status === 204 || upstream.status === 205 || upstream.status === 304) {
      return new Response(null, { status: upstream.status, headers: { "Cache-Control": "no-cache" } });
    }

    // A browser session's live view: the noVNC web client (HTML/JS/CSS/images), bytes and type as sent.
    if (/^bot-accounts\/sessions\/[a-f0-9]{32}\/view\//.test(joined)) {
      const viewHeaders = new Headers({ "Cache-Control": "private, no-store" });
      const value = upstream.headers.get("Content-Type");
      if (value) viewHeaders.set("Content-Type", value);
      return new Response(upstream.body, { status: upstream.status, headers: viewHeaders });
    }

    if (/^recordings\/[^/]+\/(media\/[^/]+\/raw|hls\/[^/]+)$/.test(joined)) {
      const mediaHeaders = new Headers({ "Cache-Control": "private, no-store" });
      // Content-Disposition carries a `?download=1` save (the server names the file).
      for (const name of ["Content-Type", "Content-Length", "Content-Range", "Accept-Ranges", "Content-Disposition"]) {
        const value = upstream.headers.get(name);
        if (value) mediaHeaders.set(name, value);
      }
      return new Response(upstream.body, { status: upstream.status, headers: mediaHeaders });
    }

    // AN IMAGE THE SERVER ANSWERS (a person's photo, a workspace image, a company logo — UI 15g)
    // goes through as the same bytes. Read as text it would be mangled. Raster types only — an SVG
    // can carry script — except a workspace's image, which agent-api sanitised (SANITISED_SVG_ROUTE). Cached privately — a
    // shared cache never holds a face.
    const imageType = contentType.split(";")[0].trim().toLowerCase();
    if (upstream.ok && (RASTER_TYPES.has(imageType) || (imageType === "image/svg+xml" && SANITISED_SVG_ROUTE.test(joined)))) {
      const imageHeaders = new Headers({ "Content-Type": imageType, "Cache-Control": "private, max-age=30",
        "X-Content-Type-Options": "nosniff", "Content-Security-Policy": "default-src 'none'; sandbox" });
      const etag = upstream.headers.get("ETag");
      if (etag) imageHeaders.set("ETag", etag);
      return new Response(await upstream.arrayBuffer(), { status: upstream.status, headers: imageHeaders });
    }

    return new Response(await upstream.text(), {
      status: upstream.status,
      headers: { "Content-Type": "application/json", "Cache-Control": "no-cache" },
    });
  } catch (err) {
    // upstream unreachable (gateway down / DNS). FAIL-LOUD (P18): return a real error body + 502 so the
    // client surfaces "backend unreachable" — never a silent empty {} that masquerades as "no data".
    const detail = err instanceof Error && err.message ? err.message : "upstream unreachable";
    return new Response(JSON.stringify({ error: "upstream_unreachable", detail }), { status: 502, headers: { "Content-Type": "application/json" } });
  }
}

type Ctx = { params: Promise<{ path: string[] }> };

export const GET = (req: NextRequest, ctx: Ctx) => forward(req, ctx.params);
export const POST = (req: NextRequest, ctx: Ctx) => forward(req, ctx.params);
export const PUT = (req: NextRequest, ctx: Ctx) => forward(req, ctx.params);
export const PATCH = (req: NextRequest, ctx: Ctx) => forward(req, ctx.params);
export const DELETE = (req: NextRequest, ctx: Ctx) => forward(req, ctx.params);
