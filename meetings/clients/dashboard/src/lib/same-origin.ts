/** Which pages a request may come from: those of this dashboard. */
import { NextResponse } from "next/server";

export function originOf(url: string | null | undefined): string | null {
  try {
    const { protocol, origin } = new URL(url ?? "");
    return protocol === "http:" || protocol === "https:" ? origin : null;
  } catch {
    return null;
  }
}

/** The origins this dashboard is served from: the one this request came to, and the configured one. */
export function ownOrigins(headers: Headers): (string | null)[] {
  const first = (name: string) => headers.get(name)?.split(",")[0].trim().toLowerCase();
  // Some load balancers name the socket's scheme here, not the page's.
  const secure = ["https", "wss"].includes(first("x-forwarded-proto") ?? "");
  const host = first("x-forwarded-host") || first("host");
  return [
    host ? originOf(`${secure ? "https" : "http"}://${host}`) : null,
    originOf(process.env.NEXTAUTH_URL),
    originOf(process.env.NEXT_PUBLIC_APP_URL),
  ];
}

/**
 * Whether a page of this dashboard sent the request. The browser says so itself in Sec-Fetch-Site,
 * which a page cannot write. Over plain HTTP it does not, and the Origin decides. Neither is a no.
 */
export function fromOwnPage(headers: Headers): boolean {
  const site = headers.get("sec-fetch-site");
  if (site) return site === "same-origin";
  const origin = headers.get("origin");
  return !!origin && originOf(origin) === origin && ownOrigins(headers).includes(origin);
}

/** The answer to a sign-in or sign-out that no page of this dashboard sent, or null when one did. */
export function refuseOtherOrigin(headers: Headers): NextResponse | null {
  if (fromOwnPage(headers)) return null;
  return NextResponse.json(
    { error: "This request did not come from a page of this dashboard. Open the dashboard at its own address.", code: "OTHER_ORIGIN" },
    { status: 403 }
  );
}
