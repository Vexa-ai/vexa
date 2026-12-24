/**
 * The address of the client that sent a request, for the limit on sign-in links.
 *
 * Next.js hands a route the headers and not the connection, and anyone can write a header. So
 * `src/instrumentation.ts` puts the connection's address into a header of our own as each request
 * arrives, over whatever the request carried there. `X-Forwarded-For` counts only when it comes from
 * a loopback address or from a proxy that DASHBOARD_TRUSTED_PROXIES names; its last entry, the one
 * that proxy added, is then the client.
 */
import { subscribe } from "node:diagnostics_channel";
import type { IncomingMessage } from "node:http";
import { BlockList, isIP } from "node:net";

const HEADER = "x-vexa-client-address";
const stamping = Symbol.for("vexa.dashboard.client-address");

/** An IPv4 address that arrives in IPv6 form is the IPv4 address. */
function plain(address: string | undefined): string {
  const text = (address ?? "").trim().toLowerCase();
  return text.startsWith("::ffff:") && text.includes(".") ? text.slice(7) : text;
}

/** The proxies in a comma-separated list of addresses and CIDR ranges, and the loopback addresses.
 *  An entry that is neither names nothing. */
export function trustedProxies(list: string | undefined): BlockList {
  const trusted = new BlockList();
  for (const entry of ["127.0.0.0/8", "::1", ...(list ?? "").split(",")]) {
    const [address, prefix, ...rest] = entry.trim().split("/");
    const version = isIP(address);
    if (!version || rest.length) continue;
    const bits = prefix === undefined ? (version === 4 ? 32 : 128) : /^\d{1,3}$/.test(prefix) ? Number(prefix) : -1;
    if (bits < 0 || bits > (version === 4 ? 32 : 128)) continue;
    trusted.addSubnet(address, bits, version === 4 ? "ipv4" : "ipv6");
  }
  return trusted;
}

export function clientAddress(peer: string | undefined, forwardedFor: string | undefined, trusted: BlockList): string {
  const from = plain(peer);
  const version = isIP(from);
  if (version && trusted.check(from, version === 4 ? "ipv4" : "ipv6")) {
    const last = plain(forwardedFor?.split(",").pop());
    if (last) return last;
  }
  return from || "unknown";
}

/** Write the client's address on every request this process receives, before Next.js sees it. */
export function stampRequests(): void {
  const trusted = trustedProxies(process.env.DASHBOARD_TRUSTED_PROXIES);
  subscribe("http.server.request.start", (message) => {
    const { request } = message as { request: IncomingMessage };
    const forwarded = request.headers["x-forwarded-for"];
    request.headers[HEADER] = clientAddress(request.socket.remoteAddress, String(forwarded ?? ""), trusted);
  });
  (globalThis as Record<symbol, unknown>)[stamping] = true;
}

/** The stamped address. Without stamping the header would be the caller's own, so it says nothing. */
export function clientAddressOf(headers: Headers): string {
  const stamped = (globalThis as Record<symbol, unknown>)[stamping] === true;
  return (stamped && headers.get(HEADER)) || "unknown";
}
