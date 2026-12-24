// Says who is signed in, asking only the gateway.
import { cookies } from "next/headers";
import { getAuthCookieName } from "@/lib/auth-cookies";
import { checkSessionToken, type SessionUser } from "@/lib/session";

export type AuthenticatedUser = SessionUser;

/**
 * Resolve the signed-in user from the auth cookie (an API token).
 *
 * Identity comes only from the gateway's `/auth/me`, which resolves the token
 * itself to its owning user. Nothing the browser sends alongside the token
 * (such as the `vexa-user-info` display cookie) is used to decide who the
 * user is. Every login path — magic link, direct login, Google / Microsoft
 * sign-in, and the hosted webapp's shared-domain session — sets this cookie.
 *
 * Returns null when there is no cookie, the token is not valid, or the
 * gateway cannot be reached.
 */
export async function getAuthenticatedUser(): Promise<AuthenticatedUser | null> {
  const cookieStore = await cookies();
  const token = cookieStore.get(getAuthCookieName())?.value;
  if (!token) return null;

  const check = await checkSessionToken(token);
  return check.status === "valid" ? check.user : null;
}

/**
 * Resolve the signed-in user's ID (see `getAuthenticatedUser`).
 * Returns the numeric user ID as a string, or null if unauthenticated.
 */
export async function getAuthenticatedUserId(): Promise<string | null> {
  return (await getAuthenticatedUser())?.id ?? null;
}
