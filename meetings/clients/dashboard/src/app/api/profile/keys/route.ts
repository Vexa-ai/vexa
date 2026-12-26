// Lists the API keys the signed-in person made, and makes new ones.
import { NextRequest, NextResponse } from "next/server";
import { getAuthenticatedUserId } from "@/lib/auth-utils";
import { isSignInName } from "@/lib/vexa-admin-api";

const getAdminConfig = () => {
  const VEXA_ADMIN_API_URL = process.env.VEXA_ADMIN_API_URL || "";
  const VEXA_ADMIN_API_KEY = process.env.VEXA_ADMIN_API_KEY || "";
  return { VEXA_ADMIN_API_URL, VEXA_ADMIN_API_KEY };
};

/** One row of admin-api's key list. It never carries the key itself. */
interface AdminToken {
  id: number;
  scopes?: string[];
  name?: string | null;
  created_at?: string | null;
  last_used_at?: string | null;
  expires_at?: string | null;
  sign_in?: boolean;
}

/**
 * GET /api/profile/keys — list the keys the user made, via admin API
 */
export async function GET(request: NextRequest) {
  const { VEXA_ADMIN_API_URL, VEXA_ADMIN_API_KEY } = getAdminConfig();

  if (!VEXA_ADMIN_API_KEY) {
    return NextResponse.json({ keys: [] });
  }

  // Resolve user from authenticated token instead of client-supplied userId
  const userId = await getAuthenticatedUserId();
  if (!userId) {
    return NextResponse.json({ error: "Not authenticated" }, { status: 401 });
  }

  try {
    const response = await fetch(`${VEXA_ADMIN_API_URL}/admin/users/${encodeURIComponent(userId)}/tokens`, {
      headers: { "X-Admin-API-Key": VEXA_ADMIN_API_KEY },
      cache: "no-store",
    });

    if (!response.ok) {
      return NextResponse.json({ keys: [] });
    }

    const tokens = (await response.json()) as AdminToken[];
    const own = tokens.filter((t) => !(t.sign_in || isSignInName(t.name)));
    const keys = own.map(
      (t) => ({
        id: String(t.id),
        scopes: t.scopes || [],
        name: t.name || null,
        created_at: t.created_at,
        last_used_at: t.last_used_at || null,
        expires_at: t.expires_at || null,
      })
    );

    return NextResponse.json({ keys });
  } catch {
    return NextResponse.json({ keys: [] });
  }
}

/**
 * POST /api/profile/keys — create a new API key via admin API
 */
export async function POST(request: NextRequest) {
  const { VEXA_ADMIN_API_URL, VEXA_ADMIN_API_KEY } = getAdminConfig();

  if (!VEXA_ADMIN_API_KEY) {
    return NextResponse.json({ error: "Admin API not configured" }, { status: 503 });
  }

  // Resolve user from authenticated token instead of client-supplied userId
  const userId = await getAuthenticatedUserId();
  if (!userId) {
    return NextResponse.json({ error: "Not authenticated" }, { status: 401 });
  }

  try {
    const body = await request.json();
    const scopes = body.scopes || body.scope; // "bot,tx" or "bot" — accept both
    const name = body.name;
    const expiresIn = body.expires_in; // seconds until expiry

    if (name !== undefined && name !== null && typeof name !== "string") {
      return NextResponse.json({ error: "The key's name must be text" }, { status: 400 });
    }
    if (isSignInName(name)) {
      return NextResponse.json(
        { error: `"${name.trim()}" is reserved for sign-in; choose another name` },
        { status: 400 }
      );
    }

    const params = new URLSearchParams();
    if (scopes) params.set("scopes", scopes);
    if (name) params.set("name", name);
    if (expiresIn) params.set("expires_in", String(expiresIn));
    const qs = params.toString();
    const url = `${VEXA_ADMIN_API_URL}/admin/users/${userId}/tokens${qs ? `?${qs}` : ""}`;

    const response = await fetch(url, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Admin-API-Key": VEXA_ADMIN_API_KEY,
      },
      body: JSON.stringify({}),
    });

    if (!response.ok) {
      const errData = await response.json().catch(() => ({}));
      return NextResponse.json(
        { error: "Failed to create API key", ...errData },
        { status: response.status }
      );
    }

    const data = await response.json();
    return NextResponse.json(data);
  } catch (error) {
    return NextResponse.json(
      { error: (error as Error).message },
      { status: 500 }
    );
  }
}
