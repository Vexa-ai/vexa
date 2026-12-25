import { KEYED_SOCKET_PREFIXES } from "@/lib/keyed-sockets";

/**
 * Which requests need a session. `src/proxy.ts` applies this to every request
 * before any route or rewrite runs.
 *
 * Everything under /api, and every rewrite to a service, needs a signed-in
 * user unless it is named below. A new route therefore needs a session until
 * someone adds it here.
 */

/** Routes that answer without a session, by exact path, with the reason. */
export const PUBLIC_ROUTES: Readonly<Record<string, string>> = {
  "/api/auth/send-magic-link": "sign-in: starts it",
  "/api/auth/verify": "sign-in: completes an emailed link",
  "/api/auth/oauth-callback": "sign-in: reads the provider session just created",
  "/api/auth/me": "sign-in: tells the browser whether it is signed in",
  "/api/auth/logout": "sign-in: clears the session",
  "/api/auth/admin-verify": "admin sign-in: checks the admin token",
  "/api/auth/admin-logout": "admin sign-in: clears the admin session",
  "/api/config": "read by the sign-in page; calls no service",
  "/api/call": "a guest of a call: the service checks the link or the seat in the body",
  "/api/health": "health check, also read by the sign-in page; takes no input",
};

/** The NextAuth endpoints, all served by /api/auth/[...nextauth]. */
const NEXTAUTH_ROUTE =
  /^\/api\/auth\/(?:providers|session|csrf|error|verify-request|_log|signout|(?:signin|callback)(?:\/[a-z0-9-]+)?)$/;

/** Path prefixes that `next.config.ts` rewrites to a service. */
export const SERVICE_REWRITES = ["/ws"] as const;

/**
 * - `public`: no session needed.
 * - `admin`: needs the admin console session.
 * - `user`: needs a signed-in user.
 */
export type Access = "public" | "admin" | "user";

const under = (path: string, prefix: string) => path === prefix || path.startsWith(`${prefix}/`);

/**
 * The spelling used to decide whether a path is protected: percent-decoded
 * and lower-cased, because the router matches some paths that way. Returns
 * null for a path that cannot be decoded.
 */
function canonicalPath(pathname: string): string | null {
  try {
    let path = pathname;
    for (let previous = ""; previous !== path; ) {
      previous = path;
      path = decodeURIComponent(path);
    }
    return path.replace(/[\\/]+/g, "/").toLowerCase();
  } catch {
    return null;
  }
}

/** Whether a path, in any spelling, is under the address of a socket that gets the person's key. */
export function underKeyedSocket(pathname: string): boolean {
  const path = canonicalPath(pathname);
  return path !== null && KEYED_SOCKET_PREFIXES.some((prefix) => under(path, prefix));
}

/** `pathname` is the request path without the base path. */
export function requiredAccess(pathname: string): Access {
  // Exceptions match the path exactly as written; any other spelling is protected.
  if (Object.hasOwn(PUBLIC_ROUTES, pathname) || NEXTAUTH_ROUTE.test(pathname)) return "public";

  const path = canonicalPath(pathname);
  if (path === null) return "user";
  if (under(path, "/api/admin")) return "admin";
  if (["/api", ...KEYED_SOCKET_PREFIXES, ...SERVICE_REWRITES].some((prefix) => under(path, prefix))) return "user";

  // Pages and static files.
  return "public";
}
