/**
 * The one socket the dashboard opens with the person's key: the live view of a
 * bot account's sign-in browser. noVNC cannot send a key, so `src/proxy.ts`
 * takes it from the session cookie and adds it on the way to the gateway.
 */

/** Nothing else is served under it. */
export const LIVE_VIEW_PREFIX = "/bot-accounts/sessions";
const LIVE_VIEW_SOCKET = /^\/bot-accounts\/sessions\/[0-9a-f]{32}\/vnc$/;

function originOf(url: string | null | undefined): string | null {
  try {
    const { protocol, origin } = new URL(url ?? "");
    return protocol === "http:" || protocol === "https:" ? origin : null;
  } catch {
    return null;
  }
}

/** The origins this dashboard is served from: the one this request came to, and the configured one. */
function ownOrigins(headers: Headers): (string | null)[] {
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
 * Whether this request may carry the person's key: a WebSocket upgrade of
 * exactly the live view's path, from a page of this dashboard. A browser always
 * names the page's origin on a WebSocket, so none is a refusal too.
 */
export function mayOpenLiveView(pathname: string, headers: Headers): boolean {
  const origin = headers.get("origin");
  return (
    LIVE_VIEW_SOCKET.test(pathname) &&
    headers.get("upgrade")?.toLowerCase() === "websocket" &&
    !!origin &&
    originOf(origin) === origin &&
    ownOrigins(headers).includes(origin)
  );
}
