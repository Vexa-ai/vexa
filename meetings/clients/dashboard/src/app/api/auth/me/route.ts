import { NextResponse } from "next/server";
import { cookies } from "next/headers";
import { getAuthCookieName } from "@/lib/auth-cookies";

/**
 * Get current user info from token.
 * Auth chain: cookie only. No fallback to env vars.
 * User identity resolved via gateway /auth/me.
 */
export async function GET() {
  const VEXA_API_URL = process.env.VEXA_API_URL;
  if (!VEXA_API_URL) {
    return NextResponse.json({ error: "VEXA_API_URL is required" }, { status: 500 });
  }

  const cookieStore = await cookies();
  const authCookieName = getAuthCookieName();
  const cookieToken = cookieStore.get(authCookieName)?.value;
  const token = cookieToken || "";

  if (!token) {
    return NextResponse.json(
      { error: "Not authenticated" },
      { status: 401 }
    );
  }

  try {
    // Resolve user identity via gateway /auth/me
    const response = await fetch(`${VEXA_API_URL}/auth/me`, {
      headers: { "X-API-Key": token },
    });

    // Only a refusal of the key ends the sign-in. A busy or failing gateway has said nothing about it.
    if (!response.ok && response.status !== 401 && response.status !== 403) {
      return NextResponse.json(
        { error: "Failed to verify authentication" },
        { status: response.status === 429 ? 429 : 503 }
      );
    }
    if (!response.ok) {
      if (cookieToken) cookieStore.delete(authCookieName);
      return NextResponse.json(
        { error: "Invalid token" },
        { status: 401 }
      );
    }

    const data = await response.json();
    const user = {
      id: data.user_id,
      email: data.email,
      name: data.name || data.email,
    };

    return NextResponse.json({ authenticated: true, user, token });
  } catch (error) {
    return NextResponse.json(
      { error: "Failed to verify authentication" },
      { status: 500 }
    );
  }
}
