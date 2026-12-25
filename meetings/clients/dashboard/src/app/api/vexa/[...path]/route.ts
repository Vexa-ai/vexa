import { NextRequest, NextResponse } from "next/server";
import { cookies } from "next/headers";
import { getAuthCookieName, getUserInfoCookieName } from "@/lib/auth-cookies";

export const dynamic = "force-dynamic";
export const revalidate = 0;

/** The key in the cookie is no longer accepted: forget it, so the next page load opens sign-in. */
function signInEnded(cookieStore: Awaited<ReturnType<typeof cookies>>): NextResponse {
  cookieStore.delete(getAuthCookieName());
  cookieStore.delete(getUserInfoCookieName());
  return NextResponse.json(
    { error: "Authentication failed", detail: "Your session may have expired. Please log in again." },
    { status: 401, headers: { "Cache-Control": "no-store" } }
  );
}

async function proxyRequest(
  request: NextRequest,
  params: Promise<{ path: string[] }>,
  method: string
): Promise<NextResponse> {
  const VEXA_API_URL = process.env.VEXA_API_URL;
  if (!VEXA_API_URL) {
    return NextResponse.json(
      { error: "VEXA_API_URL is required; dashboard API proxy has no API SSOT" },
      { status: 500 }
    );
  }

  // Get user's token from HTTP-only cookie (set during login)
  const cookieStore = await cookies();
  const userToken = cookieStore.get(getAuthCookieName())?.value;
  // Every endpoint is called with the user's own token.
  if (!userToken) {
    return NextResponse.json({ error: "Not authenticated" }, { status: 401 });
  }

  const { path } = await params;
  const pathString = path.join("/");

  // /meetings list: GET /bots (meeting-api DB — all statuses). When it cannot answer, the page is
  // told so: no other source holds the person's meetings.
  if (pathString === "meetings" && method === "GET") {
    try {
      const searchParams = request.nextUrl.searchParams;
      const qs = new URLSearchParams();
      qs.set("limit", searchParams.get("limit") || "50");
      qs.set("offset", searchParams.get("offset") || "0");
      if (searchParams.get("search")) qs.set("search", searchParams.get("search")!);
      if (searchParams.get("status")) qs.set("status", searchParams.get("status")!);
      if (searchParams.get("platform")) qs.set("platform", searchParams.get("platform")!);
      if (searchParams.get("exclude_planned")) qs.set("exclude_planned", searchParams.get("exclude_planned")!);
      const botsResp = await fetch(`${VEXA_API_URL}/bots?${qs.toString()}`, {
        headers: { "X-API-Key": userToken },
        signal: AbortSignal.timeout(5000),
      });
      if (botsResp.ok) {
        const data = await botsResp.json();
        return NextResponse.json({ meetings: data.meetings || [], has_more: data.has_more ?? false });
      }
      if (botsResp.status === 401) return signInEnded(cookieStore);
      // A refusal (402 when a subscription is needed) reaches the page as it is.
      if (botsResp.status < 500) {
        return NextResponse.json(await botsResp.json().catch(() => ({})), {
          status: botsResp.status,
          headers: { "Cache-Control": "no-store" },
        });
      }
      console.error(`[proxy] GET /bots answered ${botsResp.status}`);
    } catch (e) {
      console.error("[proxy] GET /bots failed:", e);
    }
    return NextResponse.json(
      { error: "Your meetings could not be loaded: the meeting service is unavailable (503). Please try again." },
      { status: 503, headers: { "Cache-Control": "no-store" } }
    );
  }

  // Everything else: proxy through api-gateway (handles /transcripts, /recordings, /bots, etc.)
  const searchParams = request.nextUrl.searchParams.toString();
  const url = `${VEXA_API_URL}/${pathString}${searchParams ? `?${searchParams}` : ""}`;

  const headers: HeadersInit = {
    "Content-Type": "application/json",
    "X-API-Key": userToken,
  };

  const rangeHeader = request.headers.get("range");
  if (rangeHeader) {
    headers["Range"] = rangeHeader;
  }

  try {
    const controller = new AbortController();
    const timeoutId = setTimeout(() => controller.abort(), 30000);

    const fetchOptions: RequestInit = {
      method,
      headers,
      signal: controller.signal,
    };

    if (method !== "GET" && method !== "HEAD") {
      const body = await request.text();
      if (body) {
        fetchOptions.body = body;
      }
    }

    const response = await fetch(url, { ...fetchOptions, cache: "no-store" });
    clearTimeout(timeoutId);

    const contentType = response.headers.get("content-type") || "";

    // Bytes, not text: media, and the pictures and fonts of the sign-in browser's view.
    if (/^(image|font)\//.test(contentType) || contentType.includes("audio") || contentType.includes("video") || contentType.includes("octet-stream")) {
      const mediaHeaders = new Headers({ "Cache-Control": "no-store" });
      for (const header of [
        "content-type",
        "content-length",
        "content-range",
        "accept-ranges",
        "content-disposition",
      ]) {
        const value = response.headers.get(header);
        if (value) mediaHeaders.set(header, value);
      }
      return new NextResponse(response.body, {
        status: response.status,
        headers: mediaHeaders,
      });
    }

    if (response.status === 204) {
      return new NextResponse(null, {
        status: 204,
        headers: { "Cache-Control": "no-store" },
      });
    }

    const data = await response.text();
    const upstreamAuthRejected =
      (response.status === 401 || response.status === 403) &&
      /invalid api key|missing api key|not authenticated|unauthorized/i.test(data);

    if (upstreamAuthRejected) {
      return signInEnded(cookieStore);
    }

    try {
      return NextResponse.json(JSON.parse(data), {
        status: response.status,
        headers: { "Cache-Control": "no-store" },
      });
    } catch {
      return new NextResponse(data, {
        status: response.status,
        headers: { "Content-Type": contentType, "Cache-Control": "no-store" },
      });
    }
  } catch (error) {
    const err = error as Error;
    if (err.name === "AbortError") {
      return NextResponse.json({ error: "Request timeout" }, { status: 504 });
    }
    return NextResponse.json(
      { error: `Failed to connect to API: ${err.message}` },
      { status: 502 }
    );
  }
}

export async function GET(req: NextRequest, context: { params: Promise<{ path: string[] }> }) {
  return proxyRequest(req, context.params, "GET");
}

export async function POST(req: NextRequest, context: { params: Promise<{ path: string[] }> }) {
  return proxyRequest(req, context.params, "POST");
}

export async function PUT(req: NextRequest, context: { params: Promise<{ path: string[] }> }) {
  return proxyRequest(req, context.params, "PUT");
}

export async function DELETE(req: NextRequest, context: { params: Promise<{ path: string[] }> }) {
  return proxyRequest(req, context.params, "DELETE");
}

export async function PATCH(req: NextRequest, context: { params: Promise<{ path: string[] }> }) {
  return proxyRequest(req, context.params, "PATCH");
}
