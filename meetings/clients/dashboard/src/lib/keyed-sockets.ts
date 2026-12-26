/**
 * The sockets the dashboard opens with the person's key: the live view of a bot
 * account's sign-in browser, and the sound of a voice note. A page cannot send a
 * key in a header of a socket, and one in the address would be written to logs, so `src/proxy.ts` takes it from the
 * session cookie and adds it on the way to the gateway.
 */

import { originOf, ownOrigins } from "@/lib/same-origin";

/** Nothing else is served under them. */
export const KEYED_SOCKET_PREFIXES = ["/bot-accounts/sessions", "/voice-notes"] as const;
const KEYED_SOCKETS = [/^\/bot-accounts\/sessions\/[0-9a-f]{32}\/vnc$/, /^\/voice-notes\/vn-[0-9a-f]{12}\/stream$/];

/**
 * Whether this request may carry the person's key: a WebSocket upgrade of
 * exactly one of the paths above, from a page of this dashboard. A browser always
 * names the page's origin on a WebSocket, so none is a refusal too.
 */
export function mayOpenKeyedSocket(pathname: string, headers: Headers): boolean {
  const origin = headers.get("origin");
  return (
    KEYED_SOCKETS.some((path) => path.test(pathname)) &&
    headers.get("upgrade")?.toLowerCase() === "websocket" &&
    !!origin &&
    originOf(origin) === origin &&
    ownOrigins(headers).includes(origin)
  );
}
