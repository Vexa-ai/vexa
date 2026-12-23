/**
 * The domains that serve Zoom's own meetings. A link on one of them names a meeting Zoom's web client
 * can join. zoom-x.de is Zoom X, the same service under a reseller's domain; zoomgov.com is Zoom's
 * government cloud, which has a web client of its own. A host matches as the domain itself or a
 * subdomain of it, never by substring.
 */
const ZOOM_GOV_DOMAIN = "zoomgov.com";
const ZOOM_DOMAINS = ["zoom.us", "zoom-x.de", ZOOM_GOV_DOMAIN];

const onDomain = (hostname: string, domain: string) => hostname === domain || hostname.endsWith(`.${domain}`);

export function isZoomHost(hostname: string): boolean {
  return ZOOM_DOMAINS.some((d) => onDomain(hostname, d));
}

/** The host whose web client joins the meetings of a Zoom link on `hostname`. */
export function zoomWebClientHost(hostname: string): string {
  return onDomain(hostname, ZOOM_GOV_DOMAIN) ? "www.zoomgov.com" : "app.zoom.us";
}

/** Zoom's sites per country, which the web client can pass through; none of them serves a meeting link. */
const ZOOM_SITES = /^(?:.+\.)?zoom\.(us|com|eu|com\.cn|com\.br|com\.au|de|fr|jp|ca|co\.uk)$/;

/** True for a page still on Zoom: a meeting host, or one of Zoom's own sites. */
export function onZoom(url: string): boolean {
  try {
    const { hostname } = new URL(url);
    return isZoomHost(hostname) || ZOOM_SITES.test(hostname);
  } catch { return false; }
}
