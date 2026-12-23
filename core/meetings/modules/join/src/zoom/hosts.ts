/**
 * The domains that serve Zoom's own meetings. A link on one of them names a meeting the web client at
 * app.zoom.us can join. zoom-x.de is Zoom X, the same service under a reseller's domain. A host
 * matches as the domain itself or a subdomain of it, never by substring.
 */
const ZOOM_DOMAINS = ["zoom.us", "zoom-x.de"];

export function isZoomHost(hostname: string): boolean {
  return ZOOM_DOMAINS.some((d) => hostname === d || hostname.endsWith(`.${d}`));
}
