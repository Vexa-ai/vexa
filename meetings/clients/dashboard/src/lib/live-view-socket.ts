/**
 * The one socket the dashboard opens with the person's key: the live view of a
 * bot account's sign-in browser. noVNC cannot send a key, so `src/proxy.ts`
 * takes it from the session cookie and adds it on the way to the gateway.
 */

import { originOf, ownOrigins } from "@/lib/same-origin";

/** Nothing else is served under it. */
export const LIVE_VIEW_PREFIX = "/bot-accounts/sessions";
const LIVE_VIEW_SOCKET = /^\/bot-accounts\/sessions\/[0-9a-f]{32}\/vnc$/;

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
