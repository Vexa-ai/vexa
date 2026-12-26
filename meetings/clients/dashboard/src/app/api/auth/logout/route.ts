import { NextRequest, NextResponse } from "next/server";
import { cookies } from "next/headers";
import { getAuthCookieName, getUserInfoCookieName } from "@/lib/auth-cookies";
import { refuseOtherOrigin } from "@/lib/same-origin";

/** What NextAuth keeps in the browser: its session and the leftovers of a round trip to a provider. */
const NEXTAUTH_COOKIE = /^(__Secure-|__Host-)?next-auth\./;

export async function POST(request: NextRequest) {
  const refused = refuseOtherOrigin(request.headers);
  if (refused) return refused;

  const cookieStore = await cookies();
  // The configured names, and the default ones, which an install that set its own names can still hold.
  for (const name of [getAuthCookieName(), getUserInfoCookieName(), "vexa-token", "vexa-user-info"]) {
    cookieStore.delete(name);
  }
  for (const { name } of cookieStore.getAll()) {
    // A browser takes a cookie of the prefixed names, and its removal, only with Secure.
    if (NEXTAUTH_COOKIE.test(name)) cookieStore.delete({ name, path: "/", secure: name.startsWith("__") });
  }

  return NextResponse.json({ success: true });
}
