/**
 * P20 / ADR-0012 — Complete mediation: authorize every read of a user-owned
 * resource through ONE seam, default-deny in spirit (owner-only here).
 *
 * This is the SEAM, not the policy. The desktop's read paths — GET /transcripts,
 * GET /recordings (+ /player), GET /bots, and the /ws subscribe — all route a
 * `canAccess(subject, resource, action)` decision through this port BEFORE
 * serving. A path with no `canAccess` call is the bug ADR-0012 guards against.
 *
 * `resource` is the meeting key (`platform/native_meeting_id`, i.e. desktop's
 * `keyOf`). `subject` is derived from the request (X-API-Key header value, else
 * 'local'; on /ws the header, else the `vexa.key.<key>` subprotocol entry, else
 * 'local' — a key in the URL is refused). `action` is 'read' on every read path; 'write' is reserved for when
 * write paths route through the same port.
 *
 * The DEFAULT adapter (`ownerOnly`) allows everything: the all-in-one localhost
 * is a single local user who owns every meeting, so owner-only ≡ allow-all here.
 * That is the documented P16 default — the seam ships now; real grants
 * (owner_id / visibility / an access_grants table, ADR-0003) land ADDITIVELY
 * behind this same port when sharing ships, with no read path needing to change.
 * The cloud meeting-api inherits the seam rather than reinventing it.
 */
export type CanAccess = (subject: string, resource: string, action: 'read' | 'write') => boolean;

/** P16 default: the single local user owns every meeting → allow. */
export const ownerOnly: CanAccess = () => true;

const LOOPBACK_NAMES = new Set(['localhost', '127.0.0.1', '[::1]']);
const EXTENSION_SCHEMES = new Set(['chrome-extension:', 'moz-extension:', 'safari-web-extension:']);

const parsed = (url: string): URL | null => { try { return new URL(url); } catch { return null; } };

/**
 * Whether a request may come in at all, by the page that sent it. There is no sign-in here, so without
 * this any site open in the browser could read every transcript on this machine.
 *
 * A browser names the page in `Origin`. Let through: the extension, a page served from this machine, and
 * the desktop's own page at the address it was opened by. A request without `Origin` comes from a program,
 * or from the desktop's own page.
 *
 * Bound to this machine only, the desktop also answers only to this machine's names: a site whose name is
 * pointed at 127.0.0.1 is its own page to the browser, and is told apart by `Host` alone.
 */
export function mayAsk(origin: string | undefined, hostHeader: string | undefined, boundTo: string): boolean {
  const asked = parsed(`http://${hostHeader ?? ''}`);
  const localOnly = LOOPBACK_NAMES.has(boundTo) || boundTo === '::1';
  if (localOnly && !(asked && LOOPBACK_NAMES.has(asked.hostname))) return false;
  if (origin === undefined) return true;
  const page = parsed(origin);
  if (!page) return false;
  return EXTENSION_SCHEMES.has(page.protocol) || LOOPBACK_NAMES.has(page.hostname) || page.host === asked?.host;
}
