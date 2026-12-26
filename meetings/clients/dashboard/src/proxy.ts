import { createHash } from "node:crypto";
import { NextResponse, type NextRequest } from "next/server";
import { requiredAccess, underKeyedSocket } from "@/lib/access";
import { ADMIN_COOKIE_NAME, checkAdminSessionValue } from "@/lib/admin-session";
import { getAuthCookieName, getUserInfoCookieName } from "@/lib/auth-cookies";
import { mayOpenKeyedSocket } from "@/lib/keyed-sockets";
import { checkSessionToken, type SessionCheck } from "@/lib/session";

/**
 * Session guard for the whole dashboard. It runs before every request, so no
 * API route or rewrite is reached without the session `requiredAccess` asks
 * for. There is deliberately no `config.matcher`: `src/lib/access.ts` is the
 * only place that decides what is open.
 */

/**
 * How long an accepted token is not asked about again. Pages poll and load many
 * files at once, and the gateway limits requests per client address, which for
 * the dashboard is one address for all users.
 */
const ACCEPTED_FOR_MS = 10_000;
const MAX_REMEMBERED = 5_000;
const remembered = new Map<string, { until: number; check: Promise<SessionCheck> }>();

async function checkSession(token: string): Promise<SessionCheck> {
  const key = createHash("sha256").update(token).digest("hex");
  const now = Date.now();
  const known = remembered.get(key);
  if (known && known.until > now) return known.check;

  if (remembered.size >= MAX_REMEMBERED) {
    for (const [k, entry] of remembered) if (entry.until <= now) remembered.delete(k);
    if (remembered.size >= MAX_REMEMBERED) remembered.clear();
  }
  const entry = { until: now + ACCEPTED_FOR_MS, check: checkSessionToken(token) };
  remembered.set(key, entry);
  const result = await entry.check;
  // Only an accepted token is remembered.
  if (result.status !== "valid" && remembered.get(key) === entry) remembered.delete(key);
  return result;
}

function refuse(status: 401 | 503, body: Record<string, string>): NextResponse {
  return NextResponse.json(body, { status, headers: { "Cache-Control": "no-store" } });
}

/**
 * Next.js closes a WebSocket upgrade that resolves to a route of the app, but
 * leaves the connection open when the proxy answers it. So a refused upgrade
 * goes to /api/auth/me, which answers a plain request with 401 as well.
 */
function refuseUpgrade(request: NextRequest): NextResponse {
  const url = request.nextUrl.clone();
  url.pathname = "/api/auth/me";
  url.search = "";
  return NextResponse.rewrite(url);
}

/** Pass one of these sockets on with the person's key, and nothing else that comes to its address. */
function keyedSocket(request: NextRequest, token: string): NextResponse {
  const { pathname } = request.nextUrl;
  const gateway = process.env.VEXA_API_URL;
  if (gateway && mayOpenKeyedSocket(pathname, request.headers)) {
    const headers = new Headers(request.headers);
    headers.set("x-api-key", token);
    headers.delete("cookie");
    // The address is read here, not baked into the image as a rewrite of next.config.ts
    // is: the key goes to the gateway this deployment names.
    return NextResponse.rewrite(`${gateway.replace(/\/+$/, "")}${pathname}`, { request: { headers } });
  }
  if (request.headers.has("upgrade")) return refuseUpgrade(request);
  return NextResponse.json({ error: "Not found" }, { status: 404, headers: { "Cache-Control": "no-store" } });
}

export async function proxy(request: NextRequest): Promise<NextResponse> {
  const access = requiredAccess(request.nextUrl.pathname);
  if (access === "public") {
    const response = NextResponse.next();
    // The sign-in routes answer about one person: no cache may keep that for another.
    if (request.nextUrl.pathname.startsWith("/api/auth/")) response.headers.set("Cache-Control", "no-store");
    return response;
  }

  if (access === "admin") {
    if (checkAdminSessionValue(request.cookies.get(ADMIN_COOKIE_NAME)?.value).valid) {
      return NextResponse.next();
    }
    return refuse(401, { error: "Admin authentication required", code: "ADMIN_AUTH_REQUIRED" });
  }

  const token = request.cookies.get(getAuthCookieName())?.value;
  const check = token ? await checkSession(token) : null;
  if (token && check?.status === "valid") {
    return underKeyedSocket(request.nextUrl.pathname) ? keyedSocket(request, token) : NextResponse.next();
  }

  if (request.headers.has("upgrade")) return refuseUpgrade(request);

  if (!check) return refuse(401, { error: "Not authenticated" });
  if (check.status === "unavailable") {
    return refuse(503, { error: "Could not check your session. Please try again." });
  }

  const response = refuse(401, {
    error: "Authentication failed",
    detail: "Your session may have expired. Please log in again.",
  });
  response.cookies.delete(getAuthCookieName());
  response.cookies.delete(getUserInfoCookieName());
  return response;
}
