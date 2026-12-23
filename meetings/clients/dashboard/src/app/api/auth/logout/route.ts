import { NextResponse } from "next/server";
import { cookies } from "next/headers";
import { getAuthCookieName, getUserInfoCookieName } from "@/lib/auth-cookies";

export async function POST() {
  const cookieStore = await cookies();
  // The configured names, and the default ones, which an install that set its own names can still hold.
  for (const name of [getAuthCookieName(), getUserInfoCookieName(), "vexa-token", "vexa-user-info"]) {
    cookieStore.delete(name);
  }
  // Also clear NextAuth session cookie if it exists
  cookieStore.delete("next-auth.session-token");
  cookieStore.delete("__Secure-next-auth.session-token");

  return NextResponse.json({ success: true });
}
